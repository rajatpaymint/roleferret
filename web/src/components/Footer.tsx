export const REPO_URL = 'https://github.com/rajatpaymint/roleferret';
export const SUGGEST_URL = `${REPO_URL}/issues/new?template=suggest-company.yml`;
export const IDEAS_URL = `${REPO_URL}/discussions/categories/ideas`;
export const FEATURE_URL = `${REPO_URL}/issues/new?template=feature-request.yml`;
export const MAIL_GUIDE_URL = `${REPO_URL}/blob/main/mail/README.md`;
export const CONTACT = 'hello@roleferret.com';

export function Footer() {
  return (
    <footer class="foot">
      <span>RoleFerret · free and open source (MIT)</span>
      <span class="spacer" />
      <a href="#/about">About</a>
      <a href={SUGGEST_URL} target="_blank" rel="noopener noreferrer">Suggest a company</a>
      <a href={IDEAS_URL} target="_blank" rel="noopener noreferrer">Suggest a feature</a>
      <a href={`mailto:${CONTACT}?subject=${encodeURIComponent('Remove my board')}`}>Remove my board</a>
      <a href={REPO_URL} target="_blank" rel="noopener noreferrer">GitHub</a>
    </footer>
  );
}
