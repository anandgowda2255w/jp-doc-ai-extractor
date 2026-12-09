import { useEffect, useState } from "react";
import { api, type FieldKey, type Provider } from "./api";
import Upload from "./pages/Upload";
import Review from "./pages/Review";
import Ask from "./pages/Ask";
import Evaluation from "./pages/Evaluation";

type Page = "upload" | "review" | "ask" | "evaluation";

const NAV: { id: Page; label: string; sub: string }[] = [
  { id: "upload", label: "アップロード", sub: "Upload" },
  { id: "review", label: "確認・修正", sub: "Review" },
  { id: "ask", label: "AIに質問", sub: "Ask" },
  { id: "evaluation", label: "精度評価", sub: "Accuracy" },
];

export default function App() {
  const [page, setPage] = useState<Page>("upload");
  const [selected, setSelected] = useState<number | null>(null);
  const [labels, setLabels] = useState<Record<FieldKey, string> | null>(null);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [apiDown, setApiDown] = useState(false);

  useEffect(() => {
    api.labels().then(setLabels).catch(() => setApiDown(true));
    api.health().then((h) => setProviders(h.providers)).catch(() => setApiDown(true));
  }, []);

  const openDocument = (id: number) => {
    setSelected(id);
    setPage("review");
  };

  const active = providers.find((p) => p.configured);

  return (
    <div className="layout">
      <aside className="sidebar">
        <div className="brand">
          <div className="logo">文</div>
          <div>
            <div className="brand-title">Document AI</div>
            <div className="brand-sub">日本語業務文書 抽出</div>
          </div>
        </div>
        <nav>
          {NAV.map((n) => (
            <button key={n.id} className={`nav-item ${page === n.id ? "active" : ""}`} onClick={() => setPage(n.id)}>
              <span>{n.label}</span>
              <small>{n.sub}</small>
            </button>
          ))}
        </nav>
        <div className="providers">
          <div className="providers-title">LLM providers</div>
          {providers.map((p) => (
            <div key={p.name} className="provider" title={p.model}>
              <span className={`dot ${p.configured ? (p.stats?.health === "down" ? "down" : "on") : ""}`} />
              {p.name}
              {p === active && <span className="badge small">使用中</span>}
            </div>
          ))}
        </div>
      </aside>
      <main className="content">
        {apiDown && (
          <div className="alert error">APIに接続できません。`uvicorn app.api:app --port 8000` を起動してください。</div>
        )}
        {labels && page === "upload" && <Upload onOpen={openDocument} />}
        {labels && page === "review" && <Review labels={labels} selected={selected} onSelect={setSelected} />}
        {labels && page === "ask" && <Ask onOpen={openDocument} />}
        {labels && page === "evaluation" && <Evaluation labels={labels} />}
      </main>
    </div>
  );
}
