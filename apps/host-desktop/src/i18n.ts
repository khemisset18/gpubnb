// Choix de la langue dans GPUunion Host : même moteur et mêmes traductions que le site web
// (apps/web/i18n.js + apps/web/locales/*.json), embarqués dans l'application au build.
// Aucun téléchargement à l'exécution : les dictionnaires sont inclus par Vite.
import '../../web/i18n.js';
import '../../web/i18n.css';

type Dictionary = Record<string, string>;
type I18nApi = {
  readonly lang: string;
  t(text: string): string;
  init(options: { loader?: (code: string) => Promise<Dictionary>; base?: string; noStyles?: boolean }): I18nApi;
  setLanguage(code: string, options?: { reload?: boolean }): void;
};

declare global {
  interface Window { GPUBNB_I18N: I18nApi }
}

const locales = import.meta.glob<Dictionary>('../../web/locales/*.json', { import: 'default' });

window.GPUBNB_I18N.init({
  noStyles: true,
  loader: (code: string) => {
    const load = locales[`../../web/locales/${code}.json`];
    return load ? load() : Promise.reject(new Error(`locale_${code}_missing`));
  },
});

export const t = (text: string): string => window.GPUBNB_I18N.t(text);
