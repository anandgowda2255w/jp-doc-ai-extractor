import { useCallback, useEffect, useState } from "react";
import {
  api,
  ApiError,
  type Row,
  type Region,
  type Doc,
  type DocSummary,
  type FieldKey,
} from "../api";

interface Props {
  labels: Record<FieldKey, string>;
  selected: number | null;
  onSelect: (id: number | null) => void;
}

const AMOUNTS: FieldKey[] = ["subtotal", "tax", "total"];

const yen = (v: number | null | undefined) =>
  v == null ? "—" : `¥${v.toLocaleString()}`;

export default function Review({ labels, selected, onSelect }: Props) {
  const [lowOnly, setLowOnly] = useState(false);
  const [rows, setRows] = useState<Row[]>([]);
  const [page, setPage] = useState(1);
  const [region, setRegion] = useState<Region>();
  function focus(r?: Region) {
    setRegion(r);
    if (r) setPage(r.page);
  }
  const [docs, setDocs] = useState<DocSummary[]>([]);
  const [doc, setDoc] = useState<Doc | null>(null);
  const [form, setForm] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<{
    kind: "ok" | "error";
    text: string;
  } | null>(null);
  const [showOcr, setShowOcr] = useState(false);
  const [filter, setFilter] = useState<"all" | "review" | "approved">("all");

  const loadList = useCallback(() => api.list().then(setDocs), []);

  useEffect(() => {
    loadList();
  }, [loadList]);

  useEffect(() => {
    if (selected == null && docs.length) onSelect(docs[0].id);
  }, [docs, selected, onSelect]);

  // What the server has now, when someone else saved while this form was open
  const [latest, setLatest] = useState<Doc | null>(null);

  const show = useCallback(
    (d: Doc) => {
      setDoc(d);
      setLatest(null);
      setRows(d.details.items ?? []);
      setLowOnly(false);
      setPage(1);
      setRegion(undefined);
      setForm(
        Object.fromEntries(
          Object.keys(labels).map((k) => [
            k,
            d.fields?.[k as FieldKey]?.toString() ?? "",
          ]),
        ),
      );
    },
    [labels],
  );

  useEffect(() => {
    setMessage(null);
    setLatest(null);
    if (selected == null) return setDoc(null);
    let current = true;
    api.get(selected).then((d) => current && show(d));
    return () => {
      current = false;
    };
  }, [selected, show]);

  // Nothing typed here is thrown away: the reviewer sees both versions and chooses
  const failed = async (e: unknown) => {
    setMessage({ kind: "error", text: (e as Error).message });
    if (!doc || !(e instanceof ApiError) || e.status !== 409) return;
    try {
      setLatest(await api.get(doc.id));
    } catch (gone) {
      setMessage({ kind: "error", text: (gone as Error).message });
    }
    loadList();
  };

  const save = async (approve: boolean, confirmed = false) => {
    if (!doc) return;
    try {
      const fields = Object.fromEntries(
        Object.entries(form).map(([k, v]) => [k, v.trim() || null]),
      );
      const updated = await api.review(
        doc.id,
        fields,
        approve,
        rows,
        confirmed,
        doc.revision,
      );
      setDoc(updated);
      setLatest(null);
      setMessage({
        kind: "ok",
        text: approve ? "承認しました" : "保存しました（検証を再実行）",
      });
      loadList();
    } catch (e) {
      // the server re-validated the edited values: show each problem on its field
      if (e instanceof ApiError && e.issues)
        setDoc({ ...doc, issues: e.issues });
      if (e instanceof ApiError && e.needsConfirmation) {
        const points = e.issues
          ?.filter((i) => i.level === "confirm")
          .map((i) => "・" + i.message)
          .join("\n");
        if (confirm(`原本を確認しましたか？\n\n${points}\n\nこのまま承認しますか？`))
          return save(true, true);
      }
      await failed(e);
    }
  };

  const remove = async () => {
    if (!doc || !confirm(`${doc.filename} を削除しますか？`)) return;
    try {
      await api.remove(doc.id, doc.revision);
      onSelect(null);
      loadList();
    } catch (e) {
      await failed(e);
    }
  };

  const reopen = async () => {
    if (!doc || !confirm("承認を取り消して修正しますか？")) return;
    try {
      show(await api.reopen(doc.id, doc.revision));
      setMessage(null);
      loadList();
    } catch (e) {
      await failed(e);
    }
  };

  // Approved values are read-only until the approval is taken back
  const locked = doc?.status === "approved";
  const visible = docs.filter((d) => filter === "all" || d.status === filter);
  const issueFor = (k: FieldKey) => doc?.issues?.find((i) => i.field === k);

  if (!docs.length)
    return (
      <>
        <header className="page-header">
          <h1>確認・修正</h1>
        </header>
        <div className="empty">
          まだ文書がありません。「アップロード」から追加してください。
        </div>
      </>
    );

  return (
    <>
      <header className="page-header row">
        <div>
          <h1>確認・修正</h1>
          <p>
            AIの抽出結果を原本と見比べて修正・承認します。エラーが残っている文書は承認できません。
          </p>
        </div>
        <div className="segmented compact">
          {(["all", "review", "approved"] as const).map((f) => (
            <button
              key={f}
              className={filter === f ? "selected" : ""}
              onClick={() => setFilter(f)}
            >
              {{ all: "すべて", review: "確認待ち", approved: "承認済" }[f]}
            </button>
          ))}
        </div>
      </header>

      <div className="review-grid">
        <section className="card list">
          {visible.map((d) => {
            const errors =
              d.issues?.filter((i) => i.level === "error").length ?? 0;
            return (
              <button
                key={d.id}
                className={`doc-row ${d.id === selected ? "active" : ""}`}
                onClick={() => onSelect(d.id)}
              >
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
                <div className="doc-row-sub">
                  {d.fields?.vendor_name ?? d.filename}
                </div>
                <div className="doc-row-sub">
                  #{d.id} · {yen(d.fields?.total)}
                </div>
              </button>
            );
          })}
        </section>

        {doc && (
          <section className="card preview">
            <div className="actions">
              <button
                className="btn small"
                disabled={page <= 1}
                onClick={() => setPage(page - 1)}
              >
                前へ
              </button>
              {page} / {doc.details.pages ?? 1}
              <button
                className="btn small"
                disabled={page >= (doc.details.pages ?? 1)}
                onClick={() => setPage(page + 1)}
              >
                次へ
              </button>
            </div>
            <div style={{ position: "relative" }}>
              <img
                src={api.previewUrl(doc.id) + "?page=" + page}
                alt={doc.filename}
              />
              {region?.page === page && (
                <div
                  className="marker"
                  style={{
                    left: region.box[0] * 100 + "%",
                    top: region.box[1] * 100 + "%",
                    width: (region.box[2] - region.box[0]) * 100 + "%",
                    height: (region.box[3] - region.box[1]) * 100 + "%",
                  }}
                />
              )}
            </div>
            <details>
              <summary>
                抽出履歴 · {doc.details.attempts?.length ?? 1} 回 / 保存{" "}
                {doc.details.revisions?.length ?? 0} 回
              </summary>
              {doc.details.attempts?.map((a, i) => (
                <p key={i}>
                  {i + 1}. {a.method} · エラー {a.rank[0]}
                </p>
              ))}
            </details>
            <button
              className="btn ghost small"
              onClick={() => setShowOcr((s) => !s)}
            >
              {showOcr ? "OCRテキストを隠す" : "OCRテキストを表示"}
            </button>
            {showOcr && (
              <>
                <div className="muted small-text">
                  読み取り:{" "}
                  {doc.ocr_source === "ocr"
                    ? `Tesseract OCR（信頼度 ${doc.ocr_conf?.toFixed(0)}）`
                    : "PDFテキスト"}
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
              {doc.status === "approved" && (
                <span className="badge ok">承認済</span>
              )}
            </div>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                save(false);
              }}
            >
              <label className="focus-filter">
                <input
                  type="checkbox"
                  checked={lowOnly}
                  onChange={(e) => setLowOnly(e.target.checked)}
                />{" "}
                要確認のみ（80 未満・根拠なし・警告）
              </label>
              <p className="muted small-text">
                数値は原文の読取目安です。正解確率ではありません。
              </p>
              {(Object.keys(labels) as FieldKey[]).map((k) => {
                const issue = issueFor(k);
                const ev = doc.details.evidence?.[k];
                if (lowOnly && !issue && (ev?.score ?? 0) >= 80) return null;
                return (
                  <label
                    key={k}
                    className={`field ${issue ? (issue.level === "confirm" ? "warning" : issue.level) : ""}`}
                  >
                    <span>
                      {labels[k]}{" "}
                      <small
                        className={(ev?.score ?? 0) < 80 ? "uncertain" : ""}
                        title="原文の読取スコア（確率ではありません）"
                      >
                        {ev?.score ?? "—"}
                      </small>
                    </span>
                    <input
                      onFocus={() => focus(ev)}
                      readOnly={locked}
                      value={form[k] ?? ""}
                      inputMode={AMOUNTS.includes(k) ? "numeric" : undefined}
                      placeholder={
                        AMOUNTS.includes(k)
                          ? "円"
                          : k.endsWith("date")
                            ? "YYYY-MM-DD"
                            : ""
                      }
                      onChange={(e) =>
                        setForm({ ...form, [k]: e.target.value })
                      }
                    />
                    {issue && <small>{issue.message}</small>}
                  </label>
                );
              })}
              <h4>明細 · {rows.length} 行</h4>
              <div className="ledger">
                <table>
                  <thead>
                    <tr>
                      {["品名", "数量", "単価", "金額", "税率%", "原文"].map(
                        (t) => (
                          <th key={t}>{t}</th>
                        ),
                      )}
                    </tr>
                  </thead>
                  <tbody>
                    {rows.map((r, i) => (
                      <tr key={i}>
                        {(
                          [
                            "description",
                            "quantity",
                            "unit_price",
                            "amount",
                            "tax_rate",
                          ] as const
                        ).map((k) => (
                          <td key={k}>
                            <input
                              aria-label={k + " " + (i + 1)}
                              readOnly={locked}
                              onFocus={() =>
                                focus(
                                  rows.length === doc.details.regions?.length
                                    ? doc.details.regions?.[i]
                                    : undefined,
                                )
                              }
                              value={r[k] ?? ""}
                              onChange={(e) =>
                                setRows(
                                  rows.map((v, j) =>
                                    i === j
                                      ? {
                                          ...v,
                                          [k]:
                                            k === "description"
                                              ? e.target.value
                                              : e.target.value === ""
                                                ? null
                                                : Number(e.target.value),
                                        }
                                      : v,
                                  ),
                                )
                              }
                            />
                          </td>
                        ))}
                        <td>
                          <small title="原文スコア">
                            {rows.length === doc.details.regions?.length
                              ? doc.details.regions[i].score
                              : "—"}
                          </small>
                          <button
                            type="button"
                            aria-label="行削除"
                            hidden={locked}
                            onClick={() =>
                              setRows(rows.filter((_, j) => j !== i))
                            }
                          >
                            ×
                          </button>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
              <button
                className="btn small"
                type="button"
                hidden={locked}
                onClick={() =>
                  setRows([
                    ...rows,
                    {
                      description: "",
                      quantity: 1,
                      unit_price: 0,
                      amount: 0,
                      tax_rate: null,
                    },
                  ])
                }
              >
                ＋ 行追加
              </button>
              {doc.issues
                ?.filter((x) => String(x.field) === "items")
                .map((x, i) => (
                  <p className="alert error" key={i}>
                    {x.message}
                  </p>
                ))}
              {doc.status === "approved" &&
                ["csv", "json"].map((fmt) => (
                  <a
                    className="btn small"
                    key={fmt}
                    download={"approved." + fmt}
                    href={"/api/documents/" + doc.id + "/export?fmt=" + fmt}
                  >
                    {fmt.toUpperCase()}
                  </a>
                ))}
              {message && (
                <div className={`alert ${message.kind}`}>{message.text}</div>
              )}
              {latest && (
                <div className="alert error" role="alert">
                  <strong>サーバー上の最新の内容</strong>
                  <ul>
                    {(Object.keys(labels) as FieldKey[])
                      .filter(
                        (k) =>
                          (latest.fields?.[k]?.toString() ?? "") !==
                          (form[k] ?? "").trim(),
                      )
                      .map((k) => (
                        <li key={k}>
                          {labels[k]}: {latest.fields?.[k]?.toString() || "—"}
                          （入力中: {form[k] || "—"}）
                        </li>
                      ))}
                    {JSON.stringify(latest.details.items ?? []) !==
                      JSON.stringify(rows) && <li>明細行が異なります</li>}
                    {latest.status === "approved" && <li>すでに承認済みです</li>}
                  </ul>
                  <div className="actions">
                    <button
                      type="button"
                      className="btn small"
                      onClick={() => {
                        show(latest);
                        setMessage(null);
                      }}
                    >
                      最新の内容に切り替える
                    </button>
                    {latest.status !== "approved" && (
                      <button
                        type="button"
                        className="btn small"
                        onClick={() => {
                          setDoc(latest);
                          setLatest(null);
                          setMessage(null);
                        }}
                      >
                        自分の入力を残して続ける
                      </button>
                    )}
                  </div>
                </div>
              )}
              <div className="actions">
                {locked ? (
                  <button type="button" className="btn" onClick={reopen}>
                    承認を取り消す
                  </button>
                ) : (
                  <>
                    <button
                      type="button"
                      className="btn ghost danger"
                      onClick={remove}
                    >
                      削除
                    </button>
                    <span className="spacer" />
                    <button type="submit" className="btn">
                      保存
                    </button>
                    <button
                      type="button"
                      className="btn primary"
                      onClick={() => save(true)}
                    >
                      承認
                    </button>
                  </>
                )}
              </div>
            </form>
          </section>
        )}
      </div>
    </>
  );
}
