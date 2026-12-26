/** Route-level code splitting without preact/compat: each page module loads on first visit. */
import type { FunctionComponent } from 'preact';
import { useEffect, useState } from 'preact/hooks';

type Loader = () => Promise<{ default: FunctionComponent }>;

export function lazyPage(load: Loader): FunctionComponent {
  let Comp: FunctionComponent | null = null;
  let pending: Promise<void> | null = null;
  const ensure = () =>
    (pending ??= load()
      .then((m) => void (Comp = m.default))
      .catch((e) => {
        pending = null;
        throw e;
      }));
  return function LazyPage() {
    const [, setReady] = useState(!!Comp);
    const [failed, setFailed] = useState(false);
    useEffect(() => {
      if (!Comp) ensure().then(() => setReady(true), () => setFailed(true));
    }, []);
    if (Comp) return <Comp />;
    if (failed)
      return (
        <div class="empty">
          <b>This page didn't load.</b>
          <button onClick={() => location.reload()}>Reload</button>
        </div>
      );
    return <div class="empty" aria-busy="true">Loading…</div>;
  };
}
