import type { RevisionComparison } from "../../../src/revision-comparison";

const protectedLine = /auth|digest|secret|passw|private.?key|tls_mgm|tls_(?:key|cert|ca)|ca_list|certificate|credential|bearer|token|(?:append|insert|remove)_hf/i;

export function projectArtifact(comparison: RevisionComparison): RevisionComparison {
  const redact = (line: string) => protectedLine.test(line) ? "[linha sensível oculta]" : line;
  return { ...comparison, removed: comparison.removed.map(redact), added: comparison.added.map(redact) };
}
