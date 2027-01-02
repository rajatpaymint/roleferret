import { useEffect, useState } from 'preact/hooks';
import { FEATURE_URL, REPO_URL, SUGGEST_URL } from '../components/Footer';
import { ageLabel, loadHome, logoUrl, type Home, type HomeCompany, type HomeJob } from '../data/home';
import { loadManifest, updatedLabel } from '../data/manifest';
import type { Manifest } from '../data/types';
import { useProfile } from '../profile/storage';
import type { Profile } from '../profile/types';
import { href, navigate } from '../router';
import { ResumeDrop, setPendingResume, type ReadResume } from '../components/ResumeDrop';
import { hue, monogram, safeUrl } from '../util';

const STEPS: [string, string][] = [
  ['Upload your resume', 'We read your roles, level and skills on your device (or pick them yourself). No account.'],
  ['Get a ranked inbox', 'Every morning, fresh jobs from 2,000+ startup and VC portfolio job boards, scored for you in your browser.'],
  ['Shortlist and track', 'Star the good ones, hide the rest, and follow each application from sent to offer.'],
];

const WHY: [string, string, string][] = [
  ['🔗', 'Straight from the source', 'Jobs come from company careers pages and VC portfolio boards, not reposts. Apply on the company’s own page.'],
  ['🔒', 'No account, no cookies', 'Your preferences, shortlist and tracker live only in your browser. There is no RoleFerret server; we only count anonymous page visits.'],
  ['🧑‍💻', 'Free and open source', 'MIT licensed. Anyone can read the code, suggest a company or improve the ranking.'],
  ['✦', 'Optional AI help', 'Bring your own Anthropic or OpenAI key for fit checks and cover letter drafts. Off by default.'],
];

const QUICK: [string, Record<string, string>][] = [
  ['🌍 Remote', { type: 'remote' }],
  ['💼 Consultant / Advisor', { family: 'consulting_advisory' }],
  ['🏦 VC-backed portfolios', { src: 'v' }],
  ['✨ New today', { new: '1' }],
];

/** Category tiles: [cats key, label, icon, inbox link or null for sectors (set in preferences)]. */
const CATS: [string, string, string, Record<string, string> | null][] = [
  ['remote', 'Remote', '🌍', { type: 'remote' }],
  ['vc', 'VC portfolio boards', '🏦', { src: 'v' }],
  ['consulting_advisory', 'Consulting & Advisory', '💼', { family: 'consulting_advisory' }],
  ['ai', 'AI', '🤖', null],
  ['fintech', 'Fintech', '💳', null],
  ['saas', 'SaaS', '☁️', null],
  ['consumer', 'Consumer', '🛍️', null],
  ['health', 'Health', '🩺', null],
];

function summary(p: Profile): string {
  const parts = [`${p.families.length} role ${p.families.length === 1 ? 'family' : 'families'}`];
  if (p.seniority.length) parts.push(`${p.seniority.length} seniority ${p.seniority.length === 1 ? 'level' : 'levels'}`);
  if (p.anywhere) parts.push('anywhere');
  else {
    if (p.cities.length) parts.push(p.cities.length <= 2 ? p.cities.join(' & ') : `${p.cities.length} cities`);
    if (p.remoteIndia || p.globalRemote) parts.push('remote');
  }
  if (p.sectors.length) parts.push(`${p.sectors.length} ${p.sectors.length === 1 ? 'sector' : 'sectors'}`);
  return parts.join(' · ');
}

const fmt = (n: number | undefined) => (n ?? 0).toLocaleString();

/** Inbox link params for a homepage tab + place. */
function inboxParams(tab: string, place: string, label: string): Record<string, string> {
  const p: Record<string, string> = { region: 'any' };
  if (tab !== 'all') p.family = tab;
  if (place === 'remote') p.type = 'remote';
  else if (place !== 'all') p.loc = label;
  return p;
}

function Logo({ name, logo, size = 'md' }: { name: string; logo?: string | null; size?: 'sm' | 'md' | 'lg' }) {
  const [broken, setBroken] = useState(false);
  const src = logoUrl(logo ?? null);
  return (
    <span class={'co-logo ' + size} style={{ '--h': String(hue(name)) } as Record<string, string>} aria-hidden="true">
      {src && !broken ? <img src={src} alt="" loading="lazy" decoding="async" onError={() => setBroken(true)} /> : monogram(name)}
    </span>
  );
}

function JobTile({ j, logo }: { j: HomeJob; logo?: string | null }) {
  const url = safeUrl(j.u);
  const age = ageLabel(j.d);
  const body = (
    <>
      <Logo name={j.c} logo={logo} />
      <span class="jt-body">
        <span class="jt-title">{j.t}</span>
        <span class="jt-meta">
          <b>{j.c}</b>
          {j.l && <> · {j.l}</>}
          {j.r === 1 && !/remote/i.test(j.l) && <> · Remote</>}
        </span>
      </span>
      {age && <span class={'jt-age' + (age === 'today' ? ' fresh' : '')}>{age}</span>}
    </>
  );
  return url ? (
    <a class="job-tile" href={url} target="_blank" rel="noopener noreferrer nofollow">
      {body}
    </a>
  ) : (
    <div class="job-tile">{body}</div>
  );
}

function CompanyCard({ c }: { c: HomeCompany }) {
  return (
    <a class="co-card" href={href('/inbox', { company: c.n, region: 'any' })}>
      <Logo name={c.n} logo={c.logo} size="lg" />
      <span class="co-name">{c.n}</span>
      {c.b.length > 0 && <span class="co-backers">Backed by {c.b.slice(0, 2).join(' · ')}</span>}
      <span class="co-roles">
        <b>{fmt(c.roles)}</b> open {c.roles === 1 ? 'role' : 'roles'}
      </span>
    </a>
  );
}

function Marquee({ companies }: { companies: HomeCompany[] }) {
  const list = companies.slice(0, 30);
  if (list.length < 6) return null;
  const row = list.map((c) => (
    <span class="mq-item" key={c.k}>
      <Logo name={c.n} logo={c.logo} size="sm" />
      {c.n}
    </span>
  ));
  return (
    <div class="marquee" aria-label="Some of the companies hiring today">
      <div class="mq-track">
        {row}
        <span class="mq-dup" aria-hidden="true">{row}</span>
      </div>
    </div>
  );
}

function TopJobs({ home }: { home: Home }) {
  const [tab, setTab] = useState(home.tabs[0]?.[0] || 'all');
  const [place, setPlace] = useState(home.places[0]?.[0] || 'all');
  const key = `${tab}|${place}`;
  const logos = new Map(home.companies.map((c) => [c.n.toLowerCase(), c.logo]));
  const jobs = (home.picks[key] || []).map((i) => home.jobs[i]).filter((j) => j && j.t);
  const count = home.counts[key] || 0;
  const tabLabel = home.tabs.find(([id]) => id === tab)?.[1] || '';
  const placeLabel = home.places.find(([id]) => id === place)?.[1] || '';
  const what = `${tab === 'all' ? '' : tabLabel + ' '}jobs${place === 'all' ? '' : place === 'remote' ? ', remote' : ' in ' + placeLabel}`;
  return (
    <section class="home-sec" aria-labelledby="top-jobs">
      <div class="sec-head">
        <div>
          <h3 id="top-jobs">Top jobs today</h3>
          <p class="sub flush">The newest roles at the best-backed startups. Pick your area.</p>
        </div>
      </div>
      <div class="tabs-row" role="tablist" aria-label="Role">
        {home.tabs.map(([id, label]) => (
          <button key={id} type="button" role="tab" aria-selected={tab === id} class={'tab-pill' + (tab === id ? ' on' : '')} onClick={() => setTab(id)}>
            {label}
          </button>
        ))}
      </div>
      <div class="quick place-row" role="group" aria-label="Place">
        {home.places.map(([id, label]) => (
          <button key={id} type="button" class={'chip-link' + (place === id ? ' on' : '')} aria-pressed={place === id} onClick={() => setPlace(id)}>
            {id === 'remote' ? '🌍 ' : id === 'all' ? '' : '📍 '}
            {label}
          </button>
        ))}
      </div>
      {jobs.length ? (
        <div class="job-grid">
          {jobs.map((j) => (
            <JobTile key={j.i} j={j} logo={logos.get(j.c.toLowerCase())} />
          ))}
        </div>
      ) : (
        <div class="panel empty">No picks here today. Try another place or role.</div>
      )}
      <div class="see-all">
        <a class="btn primary" href={href('/inbox', inboxParams(tab, place, placeLabel))}>
          See all {tab === 'all' ? '' : fmt(count) + ' '}
          {what} →
        </a>
        <span class="meta">
          or <a href="#/setup">set your role preferences</a> to rank them for you
        </span>
      </div>
    </section>
  );
}

/** The illustration beside the resume upload: a resume being read, the skills pulled out of it, and the
 * matched roles it turns into. Decorative only (aria-hidden); motion stops under prefers-reduced-motion. */
function ResumeArt() {
  return (
    <div class="ra" aria-hidden="true">
      <div class="ra-glow" />
      <div class="ra-doc">
        <div class="ra-head">
          <span class="ra-avatar" />
          <span class="ra-lines"><i style="width:70%" /><i style="width:45%" /></span>
        </div>
        {[92, 80, 86, 60, 74, 88, 52, 78, 66].map((w, k) => (
          <i key={k} class={'ra-line' + (k === 3 || k === 6 ? ' gap' : '')} style={`width:${w}%`} />
        ))}
        <div class="ra-scan" />
      </div>
      <span class="ra-chip c1">Product</span>
      <span class="ra-chip c2">Senior</span>
      <span class="ra-chip c3">SQL</span>
      <span class="ra-chip c4">Bengaluru</span>
      <div class="ra-jobs">
        {[
          ['Senior Product Manager', 'Fintech · Bengaluru', 96],
          ['Group PM, Payments', 'Series C · Remote India', 91],
          ['Product Lead, Growth', 'Consumer · Mumbai', 87],
        ].map(([t, m, s], k) => (
          <div class={'ra-job j' + k} key={k}>
            <span class="ra-logo" style={`--h:${[250, 290, 200][k]}`} />
            <span class="ra-jt"><b>{t}</b><small>{m}</small></span>
            <span class="ra-score">{s}</span>
          </div>
        ))}
      </div>
    </div>
  );
}

/** The resume call to action: its own full-width band. Reading happens here; the review card is /resume. */
function ResumeSection({ jobs }: { jobs?: number }) {
  const onRead = (r: ReadResume) => {
    setPendingResume(r);
    navigate('/resume');
  };
  return (
    <section class="resume-band" aria-labelledby="resume-band-h">
      <div class="rb-copy">
        <p class="rb-eyebrow">✨ Resume match · free · private</p>
        <h2 id="resume-band-h">
          Upload your resume and we'll find the <span class="rb-grad">best matching roles</span> for you.
        </h2>
        <p class="rb-sub">
          We read your roles, level, cities and skills right in your browser, then rank {jobs ? `all ${fmt(jobs)}` : 'every'} open
          startup roles against them. No sign-up, no AI key.
        </p>
        <ResumeDrop onRead={onRead} />
        <ul class="rb-trust">
          <li>🔒 Never uploaded or saved</li>
          <li>⚡ Results in seconds</li>
          <li>✏️ You review before we match</li>
        </ul>
      </div>
      <ResumeArt />
    </section>
  );
}

export default function Landing() {
  const profile = useProfile();
  const [m, setM] = useState<Manifest | null>(null);
  const [home, setHome] = useState<Home | null>(null);
  const [q, setQ] = useState('');
  useEffect(() => {
    loadManifest().then(setM, () => undefined);
    loadHome().then(setHome);
  }, []);
  const totals = home?.totals || m?.totals;
  const generated = home?.generated_at || m?.generated_at;
  const search = (e: Event) => {
    e.preventDefault();
    window.location.hash = href('/inbox', { q: q.trim(), region: 'any' });
  };
  const preview = home ? (home.picks['all|all'] || []).slice(0, 3).map((i) => home.jobs[i]).filter(Boolean) : [];
  const logos = new Map((home?.companies || []).map((c) => [c.n.toLowerCase(), c.logo]));

  return (
    <section class="home">
      <div class="hero home-hero">
        <div class="txt">
          <span class="eyebrow">Free · Open source · Updated every morning</span>
          <h1>
            {totals ? <><span class="grad">{fmt(totals.jobs)}</span> startup jobs.</> : 'Every startup job.'}
            <br />
            Ranked for you.
          </h1>
          <p class="sub lead">
            India plus global remote, straight from 2,000+ startup careers pages and VC portfolio boards. No sign-up, and your settings
            never leave your browser.
          </p>
          <form class="home-search" role="search" onSubmit={search}>
            <span aria-hidden="true">🔎</span>
            <input
              type="search"
              placeholder="Try “product manager” or “Razorpay”"
              aria-label="Search jobs by title or company"
              value={q}
              onInput={(e) => setQ((e.target as HTMLInputElement).value)}
            />
            <button type="submit" class="primary">Search jobs</button>
          </form>
          <div class="quick">
            {QUICK.map(([label, p]) => (
              <a key={label} class="chip-link" href={href('/inbox', { region: 'any', ...p })}>
                {label}
              </a>
            ))}
          </div>
          {generated && <p class="meta live-line"><span class="live-dot" aria-hidden="true" />{updatedLabel(generated)}</p>}
        </div>
        {preview.length ? (
          <div class="hero-stack" aria-label="Fresh roles">
            {preview.map((j) => (
              <JobTile key={j.i} j={j} logo={logos.get(j.c.toLowerCase())} />
            ))}
          </div>
        ) : (
          <div class="orb lg" aria-hidden="true"><div class="ring" /></div>
        )}
      </div>

      <ResumeSection jobs={totals?.jobs} />

      {profile && (
        <div class="pref-card">
          <div class="pref-head">
            <span class="pref-icon" aria-hidden="true">🎯</span>
            <div>
              <b>Your role preferences are set</b>
              <p class="sub flush">{summary(profile)}</p>
            </div>
          </div>
          <div class="pref-actions">
            <a class="btn primary xl" href="#/inbox">Open your ranked inbox →</a>
            <a class="btn xl" href="#/setup">Edit role preferences</a>
            <a class="btn xl ghostish" href="#/resume">Update from a resume</a>
          </div>
        </div>
      )}

      {totals && (
        <div class="stat-band" aria-label="Today's data">
          <div><b>{fmt(totals.jobs)}</b><span>open roles</span></div>
          <div><b>{fmt(totals.india)}</b><span>in India</span></div>
          <div><b>{fmt(totals.remote)}</b><span>global remote</span></div>
          {home?.totals.companies ? <div><b>{fmt(home.totals.companies)}</b><span>companies hiring</span></div> : <div><b>{fmt(totals.vc_board)}</b><span>from VC portfolios</span></div>}
        </div>
      )}

      {home && <Marquee companies={home.companies} />}

      {home && <TopJobs home={home} />}

      {home && home.companies.length > 0 && (
        <section class="home-sec" aria-labelledby="top-cos">
          <div class="sec-head">
            <div>
              <h3 id="top-cos">Top startups hiring</h3>
              <p class="sub flush">Backed by leading investors, ranked by backing and how much they’re hiring today.</p>
            </div>
          </div>
          <div class="co-grid">
            {home.companies.slice(0, 24).map((c) => (
              <CompanyCard key={c.k} c={c} />
            ))}
          </div>
        </section>
      )}

      {home && Object.keys(home.cats).length > 0 && (
        <section class="home-sec" aria-labelledby="cats">
          <h3 id="cats">Browse by category</h3>
          <div class="cat-grid">
            {CATS.filter(([k]) => home.cats[k]).map(([k, label, icon, p]) => (
              <a key={k} class="cat-tile" href={p ? href('/inbox', { region: 'any', ...p }) : '#/setup'} title={p ? undefined : `Pick ${label} as a sector in your role preferences`}>
                <span class="cat-icon" aria-hidden="true">{icon}</span>
                <b>{label}</b>
                <span class="meta">{fmt(home.cats[k])} roles{p ? '' : ' · rank by sector'}</span>
              </a>
            ))}
          </div>
        </section>
      )}

      <section class="home-sec" aria-labelledby="how">
        <h3 id="how">How it works</h3>
        <div class="grid3">
          {STEPS.map(([t, d], i) => (
            <div class="panel step-card" key={t}>
              <span class="num">{i + 1}</span>
              <b>{t}</b>
              <p class="sub">{d}</p>
            </div>
          ))}
        </div>
      </section>

      <section class="home-sec" aria-labelledby="why">
        <h3 id="why">Why RoleFerret</h3>
        <div class="why-grid">
          {WHY.map(([icon, t, d]) => (
            <div class="panel why-card" key={t}>
              <span class="cat-icon" aria-hidden="true">{icon}</span>
              <b>{t}</b>
              <p class="sub flush">{d}</p>
            </div>
          ))}
        </div>
      </section>

      <section class="oss-band">
        <div>
          <b>Built in the open</b>
          <p class="sub flush">RoleFerret is free and MIT licensed. Star it, suggest a company we’re missing, or ask for a feature.</p>
        </div>
        <div class="row">
          <a class="btn primary" href={REPO_URL} target="_blank" rel="noopener noreferrer">★ Star on GitHub</a>
          <a class="btn" href={SUGGEST_URL} target="_blank" rel="noopener noreferrer">Suggest a company</a>
          <a class="btn" href={FEATURE_URL} target="_blank" rel="noopener noreferrer">Request a feature</a>
        </div>
      </section>
    </section>
  );
}
