import { CONTACT, REPO_URL, SUGGEST_URL } from '../components/Footer';

export default function About() {
  return (
    <section class="prose">
      <h2>About RoleFerret</h2>
      <p class="sub lead">A free, open-source job search for startup roles in India and global remote work.</p>

      <div class="panel">
        <h3 class="first">Where the jobs come from</h3>
        <p>
          Every morning a scheduled job reads the public job boards of about a thousand startups (on platforms such as Greenhouse,
          Lever and Ashby) and the portfolio job boards of venture funds. Each listing links straight to the original posting; we keep
          only the title, company, location and a short snippet.
        </p>
        <p>
          Jobs from a fund's portfolio board are credited on the card as <b>"via &lt;fund&gt; portfolio"</b>. Thank you to those funds
          for publishing their boards.
        </p>
      </div>

      <div class="panel">
        <h3 class="first">Responsible use</h3>
        <ul>
          <li>We respect robots.txt and keep request rates low.</li>
          <li>We never get around logins, captchas or bot protection.</li>
          <li>Sites whose terms forbid scraping or republishing (such as LinkedIn, Naukri, Wellfound, Indeed and Glassdoor) are excluded.</li>
          <li>Ranking happens in your browser. Nothing you enter is sent anywhere.</li>
        </ul>
      </div>

      <div class="panel">
        <h3 class="first">Remove my board</h3>
        <p>
          Run a careers page or job board and want it left out? Email{' '}
          <a href={`mailto:${CONTACT}?subject=${encodeURIComponent('Remove my board')}`}>{CONTACT}</a> and we'll take it out of the next
          update.
        </p>
        <p>
          Know a startup we're missing? <a href={SUGGEST_URL} target="_blank" rel="noopener noreferrer">Suggest a company</a>.
        </p>
      </div>

      <div class="panel">
        <h3 class="first">License</h3>
        <p>
          RoleFerret is released under the MIT license. The code is on{' '}
          <a href={REPO_URL} target="_blank" rel="noopener noreferrer">GitHub</a>; you're welcome to fork it and run your own copy.
        </p>
      </div>
    </section>
  );
}
