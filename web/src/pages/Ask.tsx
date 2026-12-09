import { useEffect, useRef, useState } from "react";
import { api, type ToolCall } from "../api";

interface Message {
  role: "user" | "assistant";
  text: string;
  tools?: ToolCall[];
  cited?: number[];
  provider?: string;
  error?: boolean;
}

const EXAMPLES = [
  "合計金額が一番高い請求書は？",
  "見積書は何件ありますか？",
  "振込先の銀行と口座を教えて",
  "11月に発行された請求書の合計金額は？",
];

const TOOL_LABEL: Record<string, string> = {
  find_documents: "項目検索（データベース）",
  search_text: "本文の意味検索（RAG）",
};

export default function Ask({ onOpen }: { onOpen: (id: number) => void }) {
  const [messages, setMessages] = useState<Message[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => end.current?.scrollIntoView({ behavior: "smooth" }), [messages, busy]);

  const send = async (q: string) => {
    if (!q.trim() || busy) return;
    setInput("");
    setMessages((m) => [...m, { role: "user", text: q }]);
    setBusy(true);
    try {
      const a = await api.ask(q);
      setMessages((m) => [
        ...m,
        { role: "assistant", text: a.answer, tools: a.tool_calls, cited: a.cited_documents, provider: a.provider },
      ]);
    } catch (e) {
      setMessages((m) => [...m, { role: "assistant", text: (e as Error).message, error: true }]);
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <header className="page-header">
        <h1>AIに質問</h1>
        <p>
          AIが質問に応じて「項目検索（データベース）」と「本文の意味検索（RAG・BGE-M3）」を使い分け、根拠の文書を示して回答します。
        </p>
      </header>

      <section className="card chat">
        <div className="messages">
          {!messages.length && (
            <div className="examples">
              {EXAMPLES.map((q) => (
                <button key={q} className="chip" onClick={() => send(q)}>
                  {q}
                </button>
              ))}
            </div>
          )}
          {messages.map((m, i) => (
            <div key={i} className={`bubble ${m.role} ${m.error ? "error" : ""}`}>
              <div className="bubble-text">{m.text}</div>
              {m.tools && m.tools.length > 0 && (
                <details className="tools">
                  <summary>
                    使用したツール: {m.tools.map((t) => TOOL_LABEL[t.tool] ?? t.tool).join("、")}
                  </summary>
                  {m.tools.map((t, j) => (
                    <pre key={j}>
                      {t.tool}({JSON.stringify(t.args, null, 0)})
                    </pre>
                  ))}
                </details>
              )}
              {(m.cited?.length || m.provider) && (
                <div className="bubble-meta">
                  {m.cited?.map((id) => (
                    <button key={id} className="chip small" onClick={() => onOpen(id)}>
                      文書{id}
                    </button>
                  ))}
                  {m.provider && <span className="muted">{m.provider}</span>}
                </div>
              )}
            </div>
          ))}
          {busy && (
            <div className="bubble assistant">
              <div className="typing">
                <span />
                <span />
                <span />
              </div>
            </div>
          )}
          <div ref={end} />
        </div>
        <form
          className="composer"
          onSubmit={(e) => {
            e.preventDefault();
            send(input);
          }}
        >
          <input value={input} onChange={(e) => setInput(e.target.value)} placeholder="質問を入力…" disabled={busy} />
          <button className="btn primary" disabled={busy || !input.trim()}>
            送信
          </button>
        </form>
      </section>
    </>
  );
}
