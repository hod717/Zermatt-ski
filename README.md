# Ski de randonnée autour de Zermatt

Page publique : conditions du jour (bulletin SLF et météo MET Norway), itinéraires et carnet de sorties.
Les conditions se mettent à jour toutes seules deux fois par jour (7 h 30 et 17 h 15, heure d'hiver).

## Mise en ligne (une seule fois, environ 10 minutes)

1. Sur github.com, clique sur **+** en haut à droite, puis **New repository**.
   Nom : `zermatt-ski`. Choisis **Public**. Clique sur **Create repository**.
2. Sur la page du dépôt, clique sur **uploading an existing file**.
   Décompresse ce dossier, puis glisse **tout son contenu** dans la fenêtre (les dossiers `data`, `img`, `scripts`, `.github` et le fichier `index.html`). Clique sur **Commit changes**.
3. Vérifie que le dossier `.github` est bien dans le dépôt. S'il manque (les dossiers cachés passent parfois mal) :
   **Add file > Create new file**, tape comme nom `.github/workflows/update.yml`, colle le contenu du fichier `update.yml` de ce dossier, puis **Commit changes**.
4. Active le site : **Settings > Pages**. Sous *Build and deployment*, choisis **Deploy from a branch**, branche **main**, dossier **/ (root)**, puis **Save**.
5. Autorise la mise à jour automatique : **Settings > Actions > General**, tout en bas *Workflow permissions* : **Read and write permissions**, puis **Save**.
6. Lance une première mise à jour : onglet **Actions**, clique sur **Mise à jour des conditions** à gauche, puis **Run workflow**. Si l'onglet Actions demande d'activer les workflows, accepte.
7. Après une ou deux minutes, ton site est sur `https://TON-NOM.github.io/zermatt-ski/`. Colle ce lien dans une publication Facebook : l'aperçu affichera la photo du Cervin.

## Adresse e-mail pour MET Norway

MET Norway demande un contact dans chaque requête. Dans `.github/workflows/update.yml`, remplace `a-remplacer@example.com` par ton adresse e-mail (icône crayon pour modifier, puis **Commit changes**).

## Ajouter une sortie au carnet

Ouvre `data/outings.json`, clique sur le crayon, copie le bloc de la sortie existante, change les valeurs (`date`, `title`, `gain` en mètres, `minutes`, `notes`), puis **Commit changes**. Ou envoie-moi ton fichier FIT et je prépare le bloc à coller.

## Si les conditions ne se mettent pas à jour

- Onglet **Actions** : une ligne rouge indique un échec. Clique dessus pour lire le message, la page garde alors les derniers relevés.
- Quand le relevé a plus de 36 heures, la page l'indique et invite à consulter le bulletin SLF.
- Les favoris sont gardés dans le navigateur de chaque visiteur, pas partagés.

Pour sortir, consulte toujours le bulletin SLF en vigueur : cette page est un résumé.
