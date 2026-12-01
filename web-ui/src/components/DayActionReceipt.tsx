const appearances = {
  pending: { message: 'pending.', color: 'bg-amber-900/30 border-amber-800 text-amber-300' },
  completed: { message: 'completed.', color: 'bg-green-900/30 border-green-800 text-green-300' },
  failed: { message: "failed. Your action didn't go through.", color: 'bg-red-900/30 border-red-800 text-red-300' },
  unknown: { message: 'queued; status could not be confirmed.', color: 'bg-gray-800 border-gray-700 text-gray-300' },
};

export default function DayActionReceipt({
  receipt, onDismiss,
}: {
  receipt: { label: string; status: keyof typeof appearances } | null;
  onDismiss: () => void;
}) {
  const appearance = receipt && appearances[receipt.status];
  return (
    <div className={appearance ? 'max-w-7xl mx-auto px-4 sm:px-6 mt-4' : undefined}>
      <div className={appearance ? `border rounded p-3 text-sm ${appearance.color}` : undefined}>
        <span role={receipt ? 'status' : undefined} aria-live="polite" aria-atomic="true">
          {receipt && `${receipt.label}: ${appearances[receipt.status].message}`}
        </span>
        {receipt && (
          <button type="button" onClick={onDismiss} aria-label="Dismiss action receipt" className="ml-2 underline">dismiss</button>
        )}
      </div>
    </div>
  );
}
