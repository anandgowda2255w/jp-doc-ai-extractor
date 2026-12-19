from functools import lru_cache
import numpy as np
from . import config


@lru_cache
def engine():
    from rapidocr import RapidOCR, ModelType, LangRec

    if not all((config.PP_DIR / f"{task}.onnx").is_file() for task in ("det", "rec")):
        raise FileNotFoundError("Run python -m scripts.paddle_weights")
    return RapidOCR(
        params={
            "Global.use_cls": False,
            "Rec.lang_type": LangRec.JAPAN,
            "EngineConfig.onnxruntime.intra_op_num_threads": 1,
            "EngineConfig.onnxruntime.inter_op_num_threads": 1,
            **{f"{k}.model_type": ModelType.MEDIUM for k in ("Det", "Rec")},
            **{
                f"{k}.model_path": str(config.PP_DIR / (k.lower() + ".onnx"))
                for k in ("Det", "Rec")
            },
        }
    )


def recognize(img):
    out = engine()(np.array(img.convert("RGB")))
    return (
        [
            (
                float(b[:, 0].min()),
                float(b[:, 1].min()),
                float(b[:, 0].max()),
                float(b[:, 1].max()),
                t,
                float(c) * 100,
            )
            for b, t, c in zip(out.boxes, out.txts, out.scores)
        ]
        if out.txts
        else []
    )
