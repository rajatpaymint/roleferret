/** Build-time constants (vite.config.ts `define`). */

/** pipeline/features.py vocab_hash of shared/vocab.json as bundled into this build */
declare const __VOCAB_HASH__: string;

interface ImportMetaEnv {
  /** '1' keeps the dev-only mock AI provider (?mockai=1) in a production build, for local testing */
  readonly VITE_MOCKAI?: string;
  /** Cloudflare Web Analytics site token (repo variable CF_BEACON_TOKEN); unset = no analytics */
  readonly VITE_CF_BEACON?: string;
}
