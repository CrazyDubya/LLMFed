import { useEffect, useState } from 'react';
import { api, type FormEntry } from '../api/client';

/** Each roster wrestler's last five results, refreshed when the day moves on. Empty until loaded or on failure. */
export function useFederationForm(federationId: string | null | undefined, dayKey?: string | null): Record<string, FormEntry> {
  const [form, setForm] = useState<Record<string, FormEntry>>({});
  useEffect(() => {
    if (!federationId) return;
    const controller = new AbortController();
    api.getForm(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && data.form) setForm(data.form); })
      .catch(() => { /* form is a nicety; the roster still shows without it */ });
    return () => controller.abort();
  }, [federationId, dayKey]);
  return form;
}
