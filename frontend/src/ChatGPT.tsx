import { useEffect, useRef, useState } from "react";
import { request } from "./client";

type Models = Record<string, string>;
type Status = { available: boolean; connected: boolean; models: Models };
const notices: Record<string, string> = {
  denied: "Sign-in cancelled. Investigate still runs locally.",
  invalid:
    "Sign-in expired or the account changed. Try again with the original account.",
  error: "Couldn’t verify the ChatGPT connection. Try again.",
  permission:
    "To run a question, sign in again and allow “Use your ChatGPT plan”.",
};

export function Usage() {
  return (
    <a
      href="https://chatgpt.com/settings/usage"
      target="_blank"
      rel="noreferrer"
    >
      Manage usage
    </a>
  );
}

export function ChatGPT({
  disabled,
  run,
  share,
  setShare,
}: {
  disabled: boolean;
  run: (model: string) => void;
  share: boolean;
  setShare: (value: boolean) => void;
}) {
  const [status, setStatus] = useState<Status>();
  const [model, setModel] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const welcome = useRef<HTMLDialogElement>(null);
  const started = useRef(false);

  async function act(action: "check" | "models" | "start" | "disconnect") {
    setBusy(true);
    setNotice("");
    try {
      if (action === "start") {
        const { url } = await request<{ url: string }>("chatgpt/start", {});
        location.assign(url);
        return;
      }
      if (action === "disconnect") {
        setShare(false);
        const { revoked } = await request<{ revoked: boolean }>(
          "chatgpt/disconnect",
          {},
        );
        setNotice(
          revoked
            ? "Disconnected."
            : "Disconnected locally. Remove Synapse in ChatGPT settings to finish revoking access.",
        );
      }
      const next = await request<Status>("chatgpt");
      setStatus(next);
      const result = new URLSearchParams(location.search).get("chatgpt");
      if (result) {
        history.replaceState(null, "", location.pathname + location.hash);
        setNotice(Object.hasOwn(notices, result) ? notices[result] : "");
        if (next.connected && result === "welcome")
          welcome.current?.showModal();
      }
      if (next.connected) {
        const models =
          action === "models" || !Object.keys(next.models).length
            ? await request<Models>("chatgpt/models", {})
            : next.models;
        setStatus({ ...next, models });
        setModel(Object.keys(models)[0] || "");
      } else setModel("");
    } catch (e) {
      setNotice((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    if (!started.current) void act("check");
    started.current = true;
  }, []);
  if (status && !status.available) return null;
  return (
    <>
      <dialog
        ref={welcome}
        className="plan-welcome"
        aria-label="ChatGPT plan connected"
      >
        <strong>Your ChatGPT plan is connected</strong>
        <p>
          Only “Run once with ChatGPT” uses your plan. You can change app limits
          in ChatGPT settings.
        </p>
        <Usage />{" "}
        <button
          type="button"
          className="primary"
          onClick={() => welcome.current?.close()}
        >
          Got it
        </button>
      </dialog>
      <div className="gpt-options">
        <strong>
          {status?.connected ? "Using ChatGPT plan" : "Use your ChatGPT plan"}
        </strong>
        <p>
          Shared with your other apps. To stay within included usage, turn off
          credit overages in ChatGPT settings. <Usage />
        </p>
        {notice && <p role="status">{notice}</p>}
        {status?.connected ? (
          <>
            {model && (
              <>
                <label>
                  Model{" "}
                  <select
                    value={model}
                    disabled={busy}
                    onChange={(e) => setModel(e.target.value)}
                  >
                    {Object.entries(status.models).map(([id, label]) => (
                      <option key={id} value={id}>
                        {label}
                      </option>
                    ))}
                  </select>
                </label>
                <p>
                  Send this question to OpenAI for planning. Investigate stays
                  local.
                </p>
                <label>
                  <input
                    type="checkbox"
                    checked={share}
                    onChange={(e) => setShare(e.target.checked)}
                  />{" "}
                  Also send up to 12 source excerpts for selection
                </label>
              </>
            )}
            <div className="plan-actions">
              {model ? (
                <button
                  type="button"
                  className="primary"
                  disabled={busy || disabled}
                  onClick={() => run(model)}
                >
                  Run once with ChatGPT
                </button>
              ) : (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void act("models")}
                >
                  {busy ? "Loading models…" : "Retry models"}
                </button>
              )}
              <button
                type="button"
                disabled={busy}
                onClick={() => void act("disconnect")}
              >
                Disconnect
              </button>
            </div>
          </>
        ) : (
          <button
            type="button"
            className="plan-signin"
            disabled={busy}
            onClick={() => void act("start")}
          >
            Continue with ChatGPT
          </button>
        )}
      </div>
    </>
  );
}
