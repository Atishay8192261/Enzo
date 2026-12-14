import { type ProjectsClient, reasonOf } from "@enzo/chat";
import type { Project } from "@enzo/sdk";
import { type FormEvent, useCallback, useEffect, useState } from "react";

/**
 * Code projects (ADR 0041): the folders Enzo may work in. Typing a folder and pressing Add is the
 * user's yes, as `/projects add` is in the terminal; the gateway refuses the home folder,
 * ~/Library, hidden and system folders and says why. Removing one ends Enzo's access at once.
 */
export function Projects({ client }: { client: ProjectsClient }) {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [folder, setFolder] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [done, setDone] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try {
      setProjects(await client.projects());
    } catch (e: unknown) {
      setError(`Couldn't load your projects: ${reasonOf(e)}`);
    }
  }, [client]);

  useEffect(() => {
    void refresh();
  }, [refresh]);

  const act = async (work: () => Promise<string>) => {
    setBusy(true);
    setError(null);
    setDone(null);
    try {
      setDone(await work());
    } catch (e: unknown) {
      setError(reasonOf(e));
    } finally {
      setBusy(false);
      await refresh();
    }
  };

  const add = (e: FormEvent) => {
    e.preventDefault();
    const typed = folder.trim();
    if (!typed) return;
    void act(async () => {
      const p = await client.grantProject(typed);
      setFolder("");
      return `Enzo may now work in ${p.folder}. Every change, command and commit still asks you first.`;
    });
  };

  return (
    <section className="settings projects" aria-label="Code projects">
      <h2>Code projects</h2>
      <p className="muted">
        Folders Enzo may work in. Every change, command and commit still asks you first.
      </p>
      {done && <p role="status">{done}</p>}
      {error && <p role="alert">{error}</p>}
      {projects === null && !error && <p className="muted">Loading…</p>}
      {projects?.length === 0 && <p className="muted">No code projects yet.</p>}
      {projects && projects.length > 0 && (
        <ul className="project-list">
          {projects.map((p) => (
            <li key={p.id} className="project">
              <div>
                <strong>{p.name}</strong>
                <small>
                  {p.folder}
                  {p.notes ? ` · uses ${p.notes}` : ""}
                </small>
              </div>
              <button
                type="button"
                disabled={busy}
                aria-label={`Remove ${p.folder}`}
                onClick={() =>
                  void act(async () => {
                    const gone = await client.revokeProject(p.id);
                    return `Enzo no longer works in ${gone.folder}.`;
                  })
                }
              >
                Remove
              </button>
            </li>
          ))}
        </ul>
      )}
      <form onSubmit={add}>
        <input
          aria-label="Project folder"
          placeholder="A folder, e.g. ~/code/app"
          autoComplete="off"
          spellCheck={false}
          value={folder}
          onChange={(e) => setFolder(e.target.value)}
          disabled={busy}
        />
        <button type="submit" disabled={busy || !folder.trim()}>
          Add
        </button>
      </form>
    </section>
  );
}
