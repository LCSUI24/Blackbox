/** One overview metric (Req 10.1); `detail` is a second, labelled API value. */
export function MetricTile({
  label,
  value,
  detail,
}: {
  label: string;
  value: number;
  detail?: string;
}) {
  return (
    <div className="flex flex-col gap-1 rounded-md border border-line bg-surface p-4">
      <dt className="text-xs font-medium text-fg-muted">{label}</dt>
      <dd className="font-mono text-xl font-semibold tabular-nums">{value.toLocaleString("en-US")}</dd>
      {detail ? <dd className="font-mono text-[13px] text-fg-muted tabular-nums">{detail}</dd> : null}
    </div>
  );
}
