import { useEffect, useState } from "react";
import { api, type Evaluation as EvalData, type FieldKey } from "../api";

const SET_LABEL: Record<string, string> = {
  pdf: "デジタルPDF",
  scan: "スキャン画像（OCR）",
};
const MODE_LABEL: Record<string, string> = {
  rules: "ルール",
  llm: "LLM",
  hybrid: "ハイブリッド",
};

const pct = (v: number) => `${(v * 100).toFixed(1)}%`;

function Bar({ value }: { value: number }) {
  const tone = value >= 0.95 ? "good" : value >= 0.85 ? "mid" : "low";
  return (
    <div className="bar">
      <div
        className={`bar-fill ${tone}`}
        style={{ width: `${value * 100}%` }}
      />
      <span>{pct(value)}</span>
    </div>
  );
}

export default function Evaluation({
  labels,
}: {
  labels: Record<FieldKey, string>;
}) {
  const [data, setData] = useState<EvalData | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .evaluation()
      .then(setData)
      .catch((e) => setError(e.message));
  }, []);

  if (error)
    return (
      <>
        <header className="page-header">
          <h1>精度評価</h1>
        </header>
        <div className="empty">{error}</div>
      </>
    );
  if (!data) return null;

  const sets = [...new Set(data.summary.map((s) => s.set))];
  const modes = [...new Set(data.summary.map((s) => s.mode))];

  return (
    <>
      <header className="page-header">
        <h1>精度評価</h1>
        <p>
          旧ベンチマーク · 正解が分かっている合成文書 {data.documents} 件 ×
          2種類（デジタルPDF・ノイズ入りスキャン画像）で、10項目の正解率を測定しました。
        </p>
      </header>

      {!!data.benchmark?.length && (
        <section className="card">
          <h3>未学習レイアウト · 合成テスト 40 件</h3>
          <table className="table">
            <thead>
              <tr>
                <th>入力</th>
                <th>処理</th>
                <th>項目正解率</th>
                <th>明細 F1</th>
                <th>完全一致</th>
              </tr>
            </thead>
            <tbody>
              {data.benchmark.map((r) => (
                <tr key={r.ext + r.stage}>
                  <td>{r.ext.toUpperCase()}</td>
                  <td>{r.stage === "before" ? "初回" : "検証後"}</td>
                  <td>{pct(r.accuracy)}</td>
                  <td>{pct(r.f1)}</td>
                  <td>{r.perfect} / 40</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">
            完全一致には全項目と全明細の一致が必要です。JPG は Tesseract Fast
            を使用。
          </p>
        </section>
      )}
      <h3>旧ベンチマーク · 10項目のみ</h3>
      <div className="stat-grid">
        {data.summary.map((s) => (
          <div key={`${s.set}-${s.mode}`} className="card stat">
            <div className="muted">
              {SET_LABEL[s.set] ?? s.set} · {MODE_LABEL[s.mode] ?? s.mode}
            </div>
            <div className="stat-value">{pct(s.field_accuracy)}</div>
            <div className="muted small-text">
              項目正解率 · 全項目正解の文書 {pct(s.perfect_documents)}
            </div>
          </div>
        ))}
      </div>

      {sets.map((set) => (
        <section key={set} className="card">
          <div className="card-title">
            項目別の正解率: {SET_LABEL[set] ?? set}
          </div>
          <table className="table">
            <thead>
              <tr>
                <th>項目</th>
                {modes.map((m) => (
                  <th key={m}>{MODE_LABEL[m] ?? m}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {(Object.keys(labels) as FieldKey[]).map((f) => (
                <tr key={f}>
                  <td>{labels[f]}</td>
                  {modes.map((m) => {
                    const row = data.summary.find(
                      (s) => s.set === set && s.mode === m,
                    );
                    return (
                      <td key={m}>{row && <Bar value={row.per_field[f]} />}</td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          <div className="muted small-text">
            平均処理時間: OCR {data.timing[set]?.ocr?.toFixed(2) ?? "—"}秒
            {data.timing[set]?.llm != null &&
              ` · LLM ${data.timing[set].llm!.toFixed(2)}秒`}
          </div>
        </section>
      ))}
    </>
  );
}
