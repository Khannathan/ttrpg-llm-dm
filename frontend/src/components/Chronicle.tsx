// Live progress of world generation, step by step.
import { useEffect, useState } from "react";
import { api, type Job } from "../api";

export function useJob(jobId: string | null, onFinish?: (job: Job) => void) {
  const [job, setJob] = useState<Job | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!jobId) return;
    let stopped = false;
    let timer: number;
    const poll = async () => {
      try {
        const j = await api.job(jobId);
        if (stopped) return;
        setJob(j);
        setError(null);
        if (j.status === "done" || j.status === "failed") {
          onFinish?.(j);
          return;
        }
      } catch (e) {
        if (stopped) return;
        setError((e as Error).message);
      }
      timer = window.setTimeout(poll, 1000);
    };
    poll();
    return () => {
      stopped = true;
      window.clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [jobId]);
  return { job, error };
}

function useNow(active: boolean) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    if (!active) return;
    const t = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(t);
  }, [active]);
  return now;
}

function clock(seconds: number) {
  const m = Math.floor(seconds / 60);
  const s = Math.floor(seconds % 60);
  return `${m}:${s.toString().padStart(2, "0")}`;
}

export function Chronicle({ job }: { job: Job }) {
  const running = job.status === "running" || job.status === "pending";
  const now = useNow(running);
  const end = job.finished_at ? job.finished_at * 1000 : now;
  const elapsed = Math.max(0, (end - job.created_at * 1000) / 1000);
  return (
    <div aria-live="polite">
      <ol>
        {job.steps.map((s) => (
          <li key={s.key} data-status={s.status}>
            <span>{s.label}</span>
          </li>
        ))}
      </ol>
      <div className="elapsed">
        {running ? `Working for ${clock(elapsed)}` : `Took ${clock(elapsed)}`}
      </div>
    </div>
  );
}
