export function Code({ children, label }: { children: string; label: string }) {
  return (
    <pre aria-label={label} className="overflow-x-auto rounded bg-base-darker p-4 font-mono text-sm leading-relaxed text-white">
      <code>{children}</code>
    </pre>
  );
}
