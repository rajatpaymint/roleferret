export const REPO_URL = 'https://github.com/rajatpaymint/roleferret';
export const SUGGEST_URL = `${REPO_URL}/issues/new?template=suggest-company.yml`;
export const CONTACT = 'hello@roleferret.com';

export function Footer() {
  return (
    <footer class="foot">
      <span>RoleFerret · free and open source (MIT)</span>
      <span class="spacer" />
      <a href="#/about">About</a>
      <a href={SUGGEST_URL} target="_blank" rel="noopener noreferrer">Suggest a company</a>
      <a href={`mailto:${CONTACT}?subject=${encodeURIComponent('Remove my board')}`}>Remove my board</a>
      <a href={REPO_URL} target="_blank" rel="noopener noreferrer">GitHub</a>
    </footer>
  );
}
