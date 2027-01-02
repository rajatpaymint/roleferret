import '@fontsource-variable/plus-jakarta-sans/wght.css';
import './styles.css';
import { render } from 'preact';
import { App } from './app';
import { startAnalytics } from './analytics';
import { applyTheme, loadTheme } from './theme';

applyTheme(loadTheme());
render(<App />, document.getElementById('app')!);
startAnalytics();
