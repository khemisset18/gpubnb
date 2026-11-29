import { fieldsFor, runtimePending, workspaceMode } from './agentos-workspace-fields.js';

// Catalogue adapted from AgentOS_Workspaces_16. Separate from rentable GPU
// workspaces: a catalogue entry never grants execution or reservation authority.
const spaces = [
  ['missions', 'Missions', '🎯', "Objectifs, livrables et suivi d'exécution"],
  ['code', 'Code & terminal', '⌨️', 'Projets, commandes et environnements'],
  ['browser', 'Navigateur', '🌐', 'Missions web et navigation assistée'],
  ['memory', 'Mémoire', '🧠', 'Connaissances et notes persistantes'],
  ['skills', 'Compétences', '🧩', "Bibliothèque d'outils et de procédures"],
  ['evolution', 'Evolution Lab', '🧪', 'Expériences et amélioration mesurée'],
  ['training', 'GPU Training', '🔥', "Suivi de jobs d'entraînement IA"],
  ['multiagent', 'Multi-agents', '🤝', 'Équipes, rôles et délégation'],
  ['files', 'Fichiers & données', '🗂️', 'Stockage des livrables et datasets'],
  ['automation', 'Automatisation', '⏱️', 'Plans récurrents et déclencheurs'],
  ['models', 'Model Playground', '✨', 'Modèles, profils et tests'],
  ['tools', 'API & connecteurs', '🔌', 'Accès aux outils externes'],
  ['compute', 'Compute CPU / GPU', '🖥️', 'Ressources et capacités de calcul'],
  ['observability', 'Observabilité', '📈', 'Audit, événements et diagnostics'],
  ['deploy', 'Déploiement', '🚀', 'Releases, endpoints et environnements'],
  ['budgets', 'Budgets & permissions', '🛡️', 'Plafonds et règles de sécurité'],
] as const;

export function agentosCatalogue(pilotEnabled: boolean) {
  return spaces.map(([id, name, icon, description]) => ({
    id, name, icon, description,
    status: pilotEnabled ? 'PILOT' : 'IN_DEVELOPMENT',
    mode: workspaceMode(id), fields: fieldsFor(id) ?? [],
    runtimeIntegrationPending: runtimePending(id),
    autonomousExecution: false,
  }));
}
