import { useState } from "react";
import { Logo } from "./icons";
import { request } from "./client";
import "./session.css";

export function SignIn() {
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function login(key: string) {
    setBusy(true);
    setError("");
    try {
      await request("session/login", { key: key.trim() });
      new BroadcastChannel("synapse-access").postMessage("changed");
      location.reload();
    } catch (e) {
      setError(
        e instanceof Error && e.message.startsWith("Too many")
          ? e.message
          : "Couldn’t sign in. Check your access key and try again.",
      );
      setBusy(false);
    }
  }
  return (
    <main className="signin">
      <form
        onSubmit={(event) => {
          event.preventDefault();
          const form = event.currentTarget;
          void login(String(new FormData(form).get("access")));
          form.reset();
        }}
      >
        <div className="brand row">
          <Logo />
          Synapse
        </div>
        <h1>Open your workspace</h1>
        <p>Use your member key to sign in to the synthetic organization.</p>
        <label htmlFor="access">Access key</label>
        <input
          id="access"
          type="password"
          name="access"
          autoComplete="off"
          required
          placeholder="Paste your access key"
        />
        {error && <p role="alert">{error}</p>}
        <button disabled={busy} type="submit">
          {busy ? "Signing in…" : "Sign in"}
        </button>
        <label className="keyfile">
          Or open a .key file
          <input
            aria-label="Open a key file"
            type="file"
            accept=".key"
            disabled={busy}
            onChange={async (event) => {
              const file = event.target.files?.[0];
              event.target.value = "";
              if (!file) return;
              if (file.size > 128) {
                setError("Choose a Synapse key file.");
                return;
              }
              try {
                await login(await file.text());
              } catch {
                setError("Couldn’t read that file.");
              }
            }}
          />
        </label>
        <details className="key-help">
          <summary>Where do I find my key?</summary>
          <p>
            On Mac, choose the file option above, press ⌘⇧G and paste the path
            from the Synapse launcher. The key files are in the project’s hidden{" "}
            <code>.local</code> folder.
          </p>
          <p>
            For Docker, use your member’s key from the generated{" "}
            <code>.env</code> file. Keep your key private.
          </p>
        </details>
      </form>
    </main>
  );
}

export function SignOut() {
  const [error, setError] = useState(false);
  return (
    <button
      className="signout"
      onClick={async () => {
        try {
          await request("session/logout", {});
          new BroadcastChannel("synapse-access").postMessage("changed");
          history.replaceState(null, "", location.pathname);
          location.reload();
        } catch {
          setError(true);
        }
      }}
    >
      {error ? "Retry sign out" : "Sign out"}
    </button>
  );
}
