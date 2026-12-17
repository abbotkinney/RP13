// Deterministic reverse-resource scheduling planner. It plans; it does not fetch or execute.
import { ComputeError } from "./cgpu-core.js";
export function planReversePointerSchedule({ changedRids, reverseIndex = {}, tasks = [], maxAffected = 4096, maxTasks = 1024 } = {}) {
  if (!Array.isArray(changedRids) || !Array.isArray(tasks)) throw new ComputeError("INVALID_SCHEDULE", "changedRids and tasks must be arrays");
  const affected = new Set(), queue = [...new Set(changedRids)].sort();
  while (queue.length) {
    const rid = queue.shift(); if (affected.has(rid)) continue; affected.add(rid);
    if (affected.size > maxAffected) throw new ComputeError("SCHEDULE_LIMIT", "reverse dependency expansion exceeds limit");
    const dependents = reverseIndex[rid] instanceof Set ? [...reverseIndex[rid]] : (reverseIndex[rid] || []);
    for (const child of [...dependents].sort()) if (!affected.has(child)) queue.push(child);
  }
  const all = new Map();
  for (const task of tasks) {
    if (!task || typeof task.id !== "string" || !task.id || all.has(task.id)) throw new ComputeError("INVALID_SCHEDULE", "task IDs must be unique non-empty strings");
    all.set(task.id, task);
  }
  const selected = new Set(tasks.filter(t =>
    (Array.isArray(t.inputRids) && t.inputRids.some(r => affected.has(r))) ||
    (typeof t.outputRid === "string" && affected.has(t.outputRid))
  ).map(t => t.id));
  const taskQueue = [...selected].sort();
  while (taskQueue.length) {
    const id = taskQueue.shift(), current = all.get(id);
    for (const dep of current.dependsOn || []) {
      if (!all.has(dep)) throw new ComputeError("MISSING_TASK_DEPENDENCY", "unknown prerequisite task: " + dep);
      if (!selected.has(dep)) { selected.add(dep); taskQueue.push(dep); }
    }
    for (const candidate of tasks) if ((candidate.dependsOn || []).includes(id) && !selected.has(candidate.id)) {
      selected.add(candidate.id); taskQueue.push(candidate.id);
    }
    if (selected.size > maxTasks) throw new ComputeError("SCHEDULE_LIMIT", "affected task count exceeds limit");
  }
  const indegree = new Map([...selected].map(id => [id, 0])), next = new Map([...selected].map(id => [id, []]));
  for (const id of selected) for (const dep of all.get(id).dependsOn || []) if (selected.has(dep)) {
    indegree.set(id, indegree.get(id) + 1); next.get(dep).push(id);
  }
  const ready = [...indegree].filter(([, n]) => n === 0).map(([id]) => id).sort(), ordered = [];
  while (ready.length) {
    const id = ready.shift(); ordered.push(all.get(id));
    for (const child of next.get(id).sort()) {
      indegree.set(child, indegree.get(child) - 1);
      if (indegree.get(child) === 0) { ready.push(child); ready.sort(); }
    }
  }
  if (ordered.length !== selected.size) throw new ComputeError("TASK_CYCLE", "compute task dependency cycle detected");
  return Object.freeze({ schema:"lweb.cgpu.schedule.v1", phases:Object.freeze(["POINTER","ECHO","EXECUTE","VERIFY","RECEIPT"]), changed_rids:Object.freeze([...new Set(changedRids)].sort()), affected_rids:Object.freeze([...affected].sort()), task_order:Object.freeze(ordered.map(t=>t.id)), tasks:Object.freeze(ordered), execution:"PLAN_ONLY" });
}
