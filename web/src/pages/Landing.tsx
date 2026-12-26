import { useEffect, useState } from 'preact/hooks';
import { loadManifest, updatedLabel } from '../data/manifest';
import type { Manifest } from '../data/types';
import { useProfile } from '../profile/storage';

const STEPS: [string, string][] = [
  ['Tell us what you want', 'Pick roles, levels, cities and sectors. It takes a minute and needs no account.'],
  ['Get a ranked inbox', 'Fresh jobs every morning from about a thousand startup and VC portfolio job boards, scored for you right in your browser.'],
  ['Shortlist and track', 'Star the good ones, hide the rest, and follow each application from sent to offer.'],
];

export default function Landing() {
  const profile = useProfile();
  const [m, setM] = useState<Manifest | null>(null);
  useEffect(() => {
    loadManifest().then(setM, () => undefined);
  }, []);
  const start = profile ? '#/inbox' : '#/setup';

  return (
    <section>
      <div class="hero">
        <div class="txt">
          <h1>
            Every startup job in India, plus global remote, <span class="grad">ranked for you.</span>
          </h1>
          <p class="sub lead">Free and open source. No sign-up, and your settings never leave your browser.</p>
          <div class="hero-stats">
            <a class="btn primary" href={start}>
              {profile ? 'Open your inbox →' : 'Start →'}
            </a>
            <a class="btn" href="#/about">About the data</a>
          </div>
        </div>
        <div class="orb lg" aria-hidden="true"><div class="ring" /></div>
      </div>

      {m && (
        <div class="hero-stats counts" aria-label="Today's data">
          <span class="pill"><b>{m.totals.jobs.toLocaleString()}</b> open roles</span>
          <span class="pill"><b>{m.totals.india.toLocaleString()}</b> in India</span>
          <span class="pill"><b>{m.totals.remote.toLocaleString()}</b> remote</span>
          <span class="pill"><b>{m.totals.vc_board.toLocaleString()}</b> from VC portfolios</span>
          <span class="meta">{updatedLabel(m.generated_at)}</span>
        </div>
      )}

      <h3>How it works</h3>
      <div class="grid3">
        {STEPS.map(([t, d], i) => (
          <div class="panel step-card" key={t}>
            <span class="num">{i + 1}</span>
            <b>{t}</b>
            <p class="sub">{d}</p>
          </div>
        ))}
      </div>

      <h3>Your data stays yours</h3>
      <div class="panel">
        <p class="sub flush">
          There are no accounts, no tracking and no RoleFerret server. Your interests, shortlist and tracker are stored only in this
          browser. Export them to a file whenever you like, and wipe them in one click from Settings.
        </p>
      </div>

      <div class="cta-row">
        <a class="btn primary" href={start}>
          {profile ? 'Open your inbox →' : 'Set up in a minute →'}
        </a>
      </div>
    </section>
  );
}
