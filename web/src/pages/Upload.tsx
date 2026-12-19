import { useEffect, useRef, useState } from "react";
import { api, type Doc, type Mode } from "../api";

const MODES: { id: Mode; label: string; desc: string }[] = [
  { id: "hybrid", label: "ハイブリッド", desc: "LLM＋ルール（ローカル）" },
  { id: "llm", label: "LLMのみ", desc: "Tool Calling で抽出" },
  { id: "rules", label: "ルールのみ", desc: "LLM不要・高速" },
];

interface Result {
  name: string;
  doc?: Doc;
  error?: string;
}

export default function Upload({ onOpen }: { onOpen: (id: number) => void }) {
  const [mode, setMode] = useState<Mode>("rules");
  const [retry, setRetry] = useState(true);
  const [busy, setBusy] = useState<string | null>(null);
  const [results, setResults] = useState<Result[]>([]);
  const [samples, setSamples] = useState<string[]>([]);
  const [drag, setDrag] = useState(false);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    api
      .samples()
      .then(setSamples)
      .catch(() => setSamples([]));
  }, []);

  const run = async (name: string, job: () => Promise<Doc>) => {
    setBusy(name);
    try {
      const doc = await job();
      setResults((r) => [{ name, doc }, ...r]);
    } catch (e) {
      setResults((r) => [{ name, error: (e as Error).message }, ...r]);
    } finally {
      setBusy(null);
    }
  };

  const handleFiles = async (files: FileList | null) => {
    for (const f of Array.from(files ?? []))
      await run(f.name, () => api.upload(f, mode, retry));
  };

  return (
    <>
      <header className="page-header">
        <h1>文書をアップロード</h1>
        <p>
          請求書・見積書・納品書・領収書の PDF
          や画像（スキャン・スマホ写真）から、項目を自動で抽出します。
        </p>
      </header>

      <section className="card">
        <div className="card-title">抽出方式</div>
        <div className="segmented">
          {MODES.map((m) => (
            <button
              key={m.id}
              className={mode === m.id ? "selected" : ""}
              onClick={() => setMode(m.id)}
            >
              <strong>{m.label}</strong>
              <small>{m.desc}</small>
            </button>
          ))}
        </div>
        <label className="focus-filter">
          <input
            type="checkbox"
            checked={retry}
            onChange={(e) => setRetry(e.target.checked)}
          />{" "}
          検証エラー時に再読取（最大2回）
        </label>

        <div
          className={`dropzone ${drag ? "drag" : ""} ${busy ? "busy" : ""}`}
          onClick={() => !busy && input.current?.click()}
          onDragOver={(e) => {
            e.preventDefault();
            setDrag(true);
          }}
          onDragLeave={() => setDrag(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDrag(false);
            if (!busy) handleFiles(e.dataTransfer.files);
          }}
        >
          {busy ? (
            <>
              <div className="spinner" />
              <div>{busy} を処理中… OCR → AI抽出 → 検証</div>
            </>
          ) : (
            <>
              <div className="drop-icon">⬆</div>
              <div>
                ファイルをドラッグ＆ドロップ、または{" "}
                <span className="link">クリックして選択</span>
              </div>
              <small>PDF / PNG / JPG / TIFF・最大15MB</small>
            </>
          )}
          <input
            ref={input}
            type="file"
            hidden
            multiple
            accept=".pdf,.png,.jpg,.jpeg,.tif,.tiff"
            onChange={(e) => {
              handleFiles(e.target.files);
              e.target.value = "";
            }}
          />
        </div>

        {samples.length > 0 && (
          <div className="samples">
            <span className="muted">合成データで試す:</span>
            {samples
              .filter((s) => /^doc_00[123]\./.test(s))
              .map((s) => (
                <button
                  key={s}
                  className="chip"
                  disabled={!!busy}
                  onClick={() =>
                    run(s, () => api.processSample(s, mode, retry))
                  }
                >
                  {s.slice(0, 7)}{" "}
                  <small>{s.endsWith(".png") ? "スキャン" : "PDF"}</small>
                </button>
              ))}
          </div>
        )}
      </section>

      {results.length > 0 && (
        <section className="card">
          <div className="card-title">処理結果</div>
          <table className="table">
            <thead>
              <tr>
                <th>ファイル</th>
                <th>種別</th>
                <th>発行元</th>
                <th className="num">合計</th>
                <th>状態</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {results.map((r, i) => {
                const errors =
                  r.doc?.issues?.filter((x) => x.level === "error").length ?? 0;
                return (
                  <tr key={i}>
                    <td>{r.name}</td>
                    {r.doc ? (
                      <>
                        <td>{r.doc.fields?.document_type ?? "—"}</td>
                        <td>{r.doc.fields?.vendor_name ?? "—"}</td>
                        <td className="num">
                          {r.doc.fields?.total != null
                            ? `¥${r.doc.fields.total.toLocaleString()}`
                            : "—"}
                        </td>
                        <td>
                          {errors ? (
                            <span className="badge error">要確認 {errors}</span>
                          ) : (
                            <span className="badge ok">OK</span>
                          )}
                          <small className="muted"> {r.doc.seconds}s</small>
                        </td>
                        <td>
                          <button
                            className="btn small"
                            onClick={() => onOpen(r.doc!.id)}
                          >
                            確認する →
                          </button>
                        </td>
                      </>
                    ) : (
                      <td colSpan={5} className="error-text">
                        {r.error}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </section>
      )}
    </>
  );
}
