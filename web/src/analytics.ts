/**
 * Optional, cookieless page-view counts via Cloudflare Web Analytics. It loads only when the build has a
 * site token (VITE_CF_BEACON, from the repo variable CF_BEACON_TOKEN), so forks and local builds send
 * nothing, and it is skipped when the browser sends Do Not Track / Global Privacy Control. The beacon
 * gets the page URL, referrer and timing; never preferences, searches, shortlist or anything in storage
 * (hash routes carry only filter names, and the hash is not sent).
 */
export function startAnalytics(): void {
  const token = import.meta.env.VITE_CF_BEACON;
  if (!token || !/^[a-f0-9]{32}$/.test(token)) return;
  const nav = navigator as Navigator & { globalPrivacyControl?: boolean };
  if (nav.doNotTrack === '1' || nav.globalPrivacyControl) return;
  const s = document.createElement('script');
  s.defer = true;
  s.src = 'https://static.cloudflareinsights.com/beacon.min.js';
  s.setAttribute('data-cf-beacon', JSON.stringify({ token }));
  document.head.appendChild(s);
}
