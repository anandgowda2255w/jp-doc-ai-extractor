import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Doc, type DocSummary, type FieldKey } from "../api";

interface Props {
  labels: Record<FieldKey, string>;
  selected: number | null;
  onSelect: (id: number | null) => void;
}

const AMOUNTS: FieldKey[] = ["subtotal", "tax", "total"];

const yen = (v: number | null | undefined) => (v == null ? "—" : `¥${v.toLocaleString()}`);

export default function Review({ labels, selected, onSelect }: Props) {
  const [docs, setDocs] = useState<DocSummary[]>([]);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [showOcr, setShowOcr] = useState(false);
  const [filter, setFilter] = useState<"all" | "review" | "approved">("all");

  const loadList = useCallback(() => api.list().then(setDocs), []);

  useEffect(() => {
    loadList();
  }, [loadList]);

  useEffect(() => {
    if (selected == null && docs.length) onSelect(docs[0].id);
  }, [docs, selected, onSelect]);

  useEffect(() => {
    setMessage(null);
    if (selected == null) return setDoc(null);
    api.get(selected).then((d) => {
      setDoc(d);
      setForm(Object.fromEntries(Object.keys(labels).map((k) => [k, d.fields?.[k as FieldKey]?.toString() ?? ""])));
    });
  }, [selected, labels]);

  const save = async (approve: boolean) => {
    if (!doc) return;
    try {
      const fields = Object.fromEntries(Object.entries(form).map(([k, v]) => [k, v.trim() || null]));
      const updated = await api.review(doc.id, fields, approve);
      setDoc(updated);
      setMessage({ kind: "ok", text: approve ? "承認しました" : "保存しました（検証を再実行）" });
      loadList();
    } catch (e) {
      // the server re-validated the edited values: show each problem on its field
      if (e instanceof ApiError && e.issues) setDoc({ ...doc, issues: e.issues });
      setMessage({ kind: "error", text: (e as Error).message });
    }
  };

  const remove = async () => {
    if (!doc || !confirm(`${doc.filename} を削除しますか？`)) return;
    await api.remove(doc.id);
    onSelect(null);
    loadList();
  };

  const visible = docs.filter((d) => filter === "all" || d.status === filter);
  const issueFor = (k: FieldKey) => doc?.issues?.find((i) => i.field === k);

  if (!docs.length)
    return (
      <>
        <header className="page-header">
          <h1>確認・修正</h1>
        </header>
        <div className="empty">まだ文書がありません。「アップロード」から追加してください。</div>
      </>
    );

  return (
    <>
      <header className="page-header row">
        <div>
          <h1>確認・修正</h1>
          <p>AIの抽出結果を原本と見比べて修正・承認します。エラーが残っている文書は承認できません。</p>
        </div>
        <div className="segmented compact">
          {(["all", "review", "approved"] as const).map((f) => (
            <button key={f} className={filter === f ? "selected" : ""} onClick={() => setFilter(f)}>
              {{ all: "すべて", review: "確認待ち", approved: "承認済" }[f]}
            </button>
          ))}
        </div>
      </header>

      <div className="review-grid">
        <section className="card list">
          {visible.map((d) => {
            const errors = d.issues?.filter((i) => i.level === "error").length ?? 0;
            return (
              <button key={d.id} className={`doc-row ${d.id === selected ? "active" : ""}`} onClick={() => onSelect(d.id)}>
                <div className="doc-row-top">
                  <strong>{d.fields?.document_type ?? "文書"}</strong>
                  {d.status === "approved" ? (
                    <span className="badge ok">承認済</span>
                  ) : errors ? (
                    <span className="badge error">要確認 {errors}</span>
                  ) : (
                    <span className="badge">確認待ち</span>
                  )}
                </div>
                <div className="doc-row-sub">{d.fields?.vendor_name ?? d.filename}</div>
                <div className="doc-row-sub">
                  #{d.id} · {yen(d.fields?.total)}
                </div>
              </button>
            );
          })}
        </section>

        {doc && (
          <section className="card preview">
            <img src={api.previewUrl(doc.id)} alt={doc.filename} />
            <button className="btn ghost small" onClick={() => setShowOcr((s) => !s)}>
              {showOcr ? "OCRテキストを隠す" : "OCRテキストを表示"}
            </button>
            {showOcr && (
              <>
                <div className="muted small-text">
                  読み取り: {doc.ocr_source === "ocr" ? `Tesseract OCR（信頼度 ${doc.ocr_conf?.toFixed(0)}）` : "PDFテキスト"}
                </div>
                <pre className="ocr">{doc.ocr_text}</pre>
              </>
            )}
          </section>
        )}

        {doc && (
          <section className="card fields">
            <div className="fields-head">
              <div>
                <div className="card-title">{doc.filename}</div>
                <div className="muted small-text">
                  {doc.method} · {doc.seconds}秒
                </div>
              </div>
              {doc.status === "approved" && <span className="badge ok">承認済</span>}
            </div>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                save(false);
              }}
            >
              {(Object.keys(labels) as FieldKey[]).map((k) => {
                const issue = issueFor(k);
                return (
                  <label key={k} className={`field ${issue ? issue.level : ""}`}>
                    <span>{labels[k]}</span>
                    <input
                      value={form[k] ?? ""}
                      inputMode={AMOUNTS.includes(k) ? "numeric" : undefined}
                      placeholder={AMOUNTS.includes(k) ? "円" : k.endsWith("date") ? "YYYY-MM-DD" : ""}
                      onChange={(e) => setForm({ ...form, [k]: e.target.value })}
                    />
                    {issue && <small>{issue.message}</small>}
                  </label>
                );
              })}
              {message && <div className={`alert ${message.kind}`}>{message.text}</div>}
              <div className="actions">
                <button type="button" className="btn ghost danger" onClick={remove}>
                  削除
                </button>
                <span className="spacer" />
                <button type="submit" className="btn">
                  保存
                </button>
                <button type="button" className="btn primary" onClick={() => save(true)}>
                  承認
                </button>
              </div>
            </form>
          </section>
        )}
      </div>
    </>
  );
}
