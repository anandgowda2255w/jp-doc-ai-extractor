"""CPU-sized controlled experiment. Exact yen total on synthetic validation scans."""

import json, os, time, re
from pathlib import Path
import torch
from transformers import AutoProcessor, AutoModelForImageTextToText
from peft import LoraConfig, get_peft_model
from PIL import Image
from app.config import VISION_MODEL
from scripts.verify import verify

verify()

torch.manual_seed(42)
torch.set_num_threads(2)
device = "cuda" if torch.cuda.is_available() else "cpu"
source = os.environ.get("MODEL_PATH", VISION_MODEL)
processor = AutoProcessor.from_pretrained(source)
processor.image_processor.do_image_splitting = False
model = AutoModelForImageTextToText.from_pretrained(source).to(device)
records = json.loads(Path("reports/corpus.lock.json").read_text())
prompt = processor.apply_chat_template(
    [
        {
            "role": "user",
            "content": [
                {"type": "image"},
                {
                    "type": "text",
                    "text": "Read the grand total (合計金額) in yen. Answer with digits only.",
                },
            ],
        }
    ],
    add_generation_prompt=True,
)


def inputs(i):
    with Image.open(f"data/corpus/{i:03}.jpg") as im:
        return processor(
            text=prompt, images=[im.convert("RGB")], return_tensors="pt"
        ).to(device)


@torch.no_grad()
def evaluate():
    model.eval()
    rows = []
    for i in range(120, 128):
        start = time.perf_counter()
        x = inputs(i)
        y = model.generate(**x, max_new_tokens=10, do_sample=False)
        raw = processor.decode(y[0, x.input_ids.shape[1] :], skip_special_tokens=True)
        pred = re.sub("[¥￥,円 ]", "", raw.strip())
        rows.append(
            dict(
                id=i,
                answer=raw,
                correct=pred == str(records[i]["fields"]["total"]),
                seconds=time.perf_counter() - start,
            )
        )
        print(rows[-1], flush=True)
    return rows


result = {"model": VISION_MODEL, "device": device, "prompt": evaluate()}
model = get_peft_model(
    model,
    LoraConfig(
        r=4, lora_alpha=8, target_modules=r".*text_model.*self_attn\.(q_proj|v_proj)"
    ),
)
model.train()
optimizer = torch.optim.AdamW(
    [p for p in model.parameters() if p.requires_grad], lr=0.0002
)
for i in range(16):
    x = inputs(i)
    y = processor.tokenizer(
        " " + str(records[i]["fields"]["total"]) + "<end_of_utterance>",
        add_special_tokens=False,
        return_tensors="pt",
    ).input_ids.to(device)
    labels = torch.cat([torch.full_like(x.input_ids, -100), y], 1)
    x["input_ids"] = torch.cat([x.input_ids, y], 1)
    x["attention_mask"] = torch.ones_like(labels)
    optimizer.zero_grad()
    loss = model(**x, labels=labels, use_cache=False).loss
    loss.backward()
    optimizer.step()
    print(i, loss.item(), flush=True)
model.save_pretrained("data/adapter")
result["lora"] = evaluate()
Path("reports/vision.json").write_text(json.dumps(result, indent=2, ensure_ascii=False))
