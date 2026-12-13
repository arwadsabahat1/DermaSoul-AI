/** Small CSS-only identity mark. Decorative; activity reflects the real request state. */
export function AssistantOrb({ busy = false }: { busy?: boolean }) {
  return <span className="ds-assistant-orb" data-busy={busy} aria-hidden="true">
    <span className="ds-assistant-orb-core" />
    <span className="ds-assistant-orb-glint" />
    <span className="ds-assistant-orb-orbit"><i /><i /><i /></span>
  </span>;
}
