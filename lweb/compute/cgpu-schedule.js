// Deterministic reverse-resource scheduling planner. It plans; it does not fetch or execute.
import { ComputeError } from "./cgpu-core.js";

export function planReversePointerSchedule({ changedRids, reverseIndex = {}, tasks = [], maxAffected = 4096, maxTasks = 1024 } = {}) {
  if (!Array.isArray(changedRids) || !Array.isArray(tasks)) throw new ComputeError("INVALID_SCHEDULE", "changedRids and tasks must be arrays");
  const affected = new Set(), queue = [...new Set(changedRids)].sort();
  while (queue.length) {
    const rid = queue.shift();
    if (affected.has(rid)) continue;
    affected.add(rid);
    if (affected.size > maxAffected) throw new ComputeError("SCHEDULE_LIMIT", "reverse dependency expansion exceeds limit");
    const dependents = reverseIndex[rid] instanceof Set ? [...reverseIndex[rid]] : (reverseIndex[rid] || []);
    for (const child of [...dependents].sort()) if (!affected.has(child)) queue.push(child);
  }
  const selected = tasks.filter(t => Array.isArray(t.inputRids) && t.inputRids.some(r => affected.has(r)) || typeof t.outputRid === "string" && affected.has(t.outputRid));
  if (selected.length > maxTasks) throw new ComputeError("SCHEDULE_LIMIT", "affected task count exceeds limit");
  const byId = new Map(selected.map(t => [t.id, t]));
  if (byId.size !== selected.length || [...byId.keys()].some(k => typeof k !== "string" || !k)) throw new ComputeError("INVALID_SCHEDULE", "selected task IDs must be unique non-empty strings");
  const indegree = new Map([...byId.keys()].map(id => [id, 0])), next = new Map([...byId.keys()].map(id => [id, []]));
  for (const task of selected) for (const dep of task.dependsOn || []) if (byId.has(dep)) {
    indegree.set(task.id, indegree.get(task.id) + 1); next.get(dep).push(task.id);
  }
  const ready = [...indegree].filter(([, n]) => n === 0).map(([id]) => id).sort(), ordered = [];
  while (ready.length) {
    const id = ready.shift(); ordered.push(byId.get(id));
    for (const child of next.get(id).sort()) {
      indegree.set(child, indegree.get(child) - 1);
      if (indegree.get(child) === 0) { ready.push(child); ready.sort(); }
    }
  }
  if (ordered.length !== selected.length) throw new ComputeError("TASK_CYCLE", "compute task dependency cycle detected");
  return Object.freeze({
    schema: "lweb.cgpu.schedule.v1",
    phases: Object.freeze(["POINTER", "ECHO", "EXECUTE", "VERIFY", "RECEIPT"]),
    changed_rids: Object.freeze([...new Set(changedRids)].sort()),
    affected_rids: Object.freeze([...affected].sort()),
    task_order: Object.freeze(ordered.map(t => t.id)),
    tasks: Object.freeze(ordered),
    execution: "PLAN_ONLY",
  });
}
