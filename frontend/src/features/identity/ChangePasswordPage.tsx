import { useMutation } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";

import { changePassword, fetchMe, type Me } from "./api";
import { ProblemNotice } from "./ProblemNotice";
import { useSetSession } from "./session";

const MIN_LENGTH = 12;

export function ChangePasswordPage({ me }: { me: Me }) {
  const setSession = useSetSession();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [confirmation, setConfirmation] = useState("");
  const mismatch = confirmation.length > 0 && next !== confirmation;

  const mutation = useMutation({
    mutationFn: async () => {
      await changePassword(me.csrf_token, current, next);
      return fetchMe();
    },
    onSuccess: (updated) => setSession(updated),
  });

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!mismatch) mutation.mutate();
  }

  return (
    <main className="workspace auth-page">
      <section className="status-panel" aria-labelledby="password-heading">
        <p className="eyebrow">Account security</p>
        <h1 id="password-heading">Choose a new password</h1>
        <p className="lede">
          Your account uses a temporary password. Choose your own password to
          continue.
        </p>
        <form className="form" onSubmit={submit}>
          <label>
            Temporary password
            <input
              type="password"
              autoComplete="current-password"
              required
              value={current}
              onChange={(event) => setCurrent(event.target.value)}
            />
          </label>
          <label>
            New password
            <input
              type="password"
              autoComplete="new-password"
              required
              minLength={MIN_LENGTH}
              aria-describedby="password-rules"
              value={next}
              onChange={(event) => setNext(event.target.value)}
            />
          </label>
          <p id="password-rules" className="hint">
            At least {MIN_LENGTH} characters, without leading or trailing
            spaces.
          </p>
          <label>
            Confirm new password
            <input
              type="password"
              autoComplete="new-password"
              required
              aria-invalid={mismatch}
              value={confirmation}
              onChange={(event) => setConfirmation(event.target.value)}
            />
          </label>
          {mismatch ? (
            <p className="field-error" role="alert">
              The passwords do not match.
            </p>
          ) : null}
          <ProblemNotice
            error={mutation.error}
            fallback="The password could not be changed."
          />
          <button type="submit" disabled={mutation.isPending || mismatch}>
            {mutation.isPending ? "Saving…" : "Save password"}
          </button>
        </form>
      </section>
    </main>
  );
}
