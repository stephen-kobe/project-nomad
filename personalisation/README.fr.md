# NOMAD personnalisé en français

Ce profil conserve les sources de la personnalisation française et les choix de contenus réalisés le 30 novembre 2026. Le dépôt amont reste [Crosstalk-Solutions/project-nomad](https://github.com/Crosstalk-Solutions/project-nomad). La branche personnalisée part des sources **1.35.2** ; l’installation de référence fonctionnait en **1.35.1**. L’outil de migration conserve les images exactes de cette installation, sans la mettre à jour.

## Ce qui est versionné

- Les titres, descriptions, libellés et formulaires du tableau de bord en français, directement dans les composants React. Les liens utilisent toujours les mécanismes de navigation de NOMAD.
- Les extensions des cartes françaises : relief, courbes de niveau, activités de plein air, hydrographie et couches nature, avec leurs attributions. Les lots de tuiles restent des données externes.
- Le sommaire, les 15 notices et les empreintes des PDF du fonds « crises, autonomie, santé, jardinage et radio ». Les documents tiers sont téléchargés chez leurs éditeurs, sans être republiés dans Git.
- Les versions et empreintes des huit ZIM français, l’inventaire des 35 archives anglaises conservées et les sélections Kolibri : 3 843 ressources Khan Academy, 467 ressources PhET et 8 jeux Blockly français.
- Les scripts d’installation, de mise à jour et de migration.

Les données, les bases, les mots de passe, les sessions et les archives volumineuses ne sont jamais ajoutés au dépôt. Une installation neuve crée ses propres secrets. Une migration privée conserve les comptes existants, dont le compte Kolibri `nomad`, avec **connexion obligatoire**.

## Transférer cette machine à l’identique — méthode recommandée

Cette méthode transfère aussi les cartes déjà téléchargées, les archives anglaises conservées, l’inventaire Homebox, les comptes et les contenus Kolibri, sans refaire les téléchargements ou la configuration initiale.

Prérequis : Linux avec Docker Engine et Docker Compose v2, Python **3.10 ou plus**, accès `sudo`, même architecture processeur pour les images sauvegardées. Sur la machine de destination, conserver les mêmes ports disponibles. Prévoir un disque externe ayant assez d’espace pour **toutes les données + les images Docker + 10 % de marge**. La restauration refuse une destination non vide et les conteneurs NOMAD déjà existants.

Depuis les sources du fork, sur la machine actuelle :

```bash
sudo python3 personalisation/scripts/migration.py exporter /media/DISQUE/nomad-fr
```

L’export arrête temporairement les applications pour copier des bases cohérentes, puis les redémarre même si la copie échoue. Il ne supprime aucune donnée de l’installation. Le dossier produit contient `manifest.json`, `images.tar` et `donnees.tar`, avec des empreintes SHA-256. **Il contient des secrets et des données personnelles : le conserver sur un support privé ; ne pas l’envoyer sur GitHub.** Les permissions locales sont restreintes. Le support doit être chiffré si nécessaire ; l’outil ne prétend pas chiffrer l’export.

Sur la nouvelle machine, copier aussi le dépôt (une copie sur clé USB suffit), installer Docker/Compose et lancer :

```bash
sudo python3 personalisation/scripts/migration.py restaurer /media/DISQUE/nomad-fr \
  --ancien-hote ANCIENNE_IP --nouvel-hote NOUVELLE_IP
```

Les raccourcis qui pointaient vers `ANCIENNE_IP` seront corrigés vers `NOUVELLE_IP`. Les liens vers d’autres appareils seront conservés. Les ports sont conservés ; aucune connexion Internet n’est nécessaire à la restauration après installation de Docker. Par défaut, la destination est `/opt/project-nomad` ; l’option `--installation /autre/chemin` permet de déplacer les volumes correspondants.

L’export refuse les volumes persistants hors du dossier d’installation et les volumes nommés inconnus, pour ne pas annoncer une sauvegarde complète qui oublierait des données. Le volume de communication de l’updater est éphémère et recréé. Les périphériques matériels spécifiques doivent également exister sur la machine de destination.

## Installer à neuf depuis le fork

Cette option crée une installation française avec de nouveaux comptes. Elle nécessite Internet pour compiler l’image, récupérer les dépendances et télécharger les contenus. Les éditeurs peuvent déplacer ou retirer des fichiers : les empreintes refusent une source modifiée plutôt que de remplacer silencieusement un document. La migration ci-dessus reste le moyen de conserver exactement les contenus présents aujourd’hui.

```bash
git clone https://github.com/stephen-kobe/project-nomad.git
cd project-nomad
./personalisation/installer.sh --plan
sudo ./personalisation/installer.sh --hote NOUVELLE_IP
```

Prérequis : Docker, Compose v2, Git, Python 3.10+, droits `sudo`, au moins **50 Go libres** pour le profil français, la construction de l’image et une marge de fonctionnement. L’installateur ne remplace pas une installation existante. Il construit l’image depuis ces sources, génère les secrets MySQL/NOMAD, installe Kiwix, Kolibri et Homebox, télécharge les huit ZIM vérifiés, reconstitue le fonds PDF, crée son raccourci et configure Kolibri en français avec les sélections enregistrées. Le fichier privé des identifiants Kolibri se trouve dans `storage/kolibri-gen2/.nomad-admin-credentials.json` et n’est jamais publié.

Si un téléchargement échoue, la copie finale n’est pas installée ; les fichiers déjà complets et vérifiés sont réutilisés :

```bash
sudo ./personalisation/installer.sh --hote NOUVELLE_IP --reprendre-contenus
```

L’installation neuve ne retélécharge pas les 35 archives anglaises et les gros lots cartographiques de référence. Pour les retrouver, utiliser la migration intégrale. Les extensions cartographiques versionnées sont activées si le dossier de données `storage/maps/france-topo/dem` est présent. Les bibliothèques Studio Kolibri évoluent ; les versions du catalogue et les identifiants sélectionnés sont documentés dans le manifeste, tandis que la migration conserve la version téléchargée à l’identique.

## Continuer les travaux sur le fork

Les sources de travail sont dans `/home/nomad/Projects/project-nomad`. `origin` doit pointer vers `stephen-kobe/project-nomad`, et `upstream` vers le dépôt Crosstalk Solutions. Une fois le fork publié :

```bash
git switch -c travaux/nom-du-changement
# modifier, vérifier, puis :
git add CHEMINS_MODIFIES
git commit -m "Décrire le changement"
git push -u origin travaux/nom-du-changement
```

Pour recevoir les évolutions du projet d’origine, faire un `git fetch upstream`, comparer puis intégrer les changements dans une branche de travail. Éviter les mises à jour automatiques de l’image officielle qui remplaceraient cette version personnalisée. Le service updater amont est retiré du compose généré ; les mises à jour de ce profil passent par le dépôt.

Après une sauvegarde privée, appliquer une nouvelle compilation du fork sur l’installation actuelle :

```bash
sudo ./personalisation/installer.sh --mise-a-jour --hote ADRESSE_DE_LA_MACHINE
```

Cette commande reconstruit l’image française, garde les secrets et les volumes, sauvegarde l’ancien compose et retire les anciens montages de fichiers JS compilés. Elle conserve les données et les comptes. Elle ne retélécharge pas les contenus.

## Vérifications

```bash
python3 -m unittest discover -s personalisation/tests -v
python3 -m py_compile personalisation/scripts/*.py
bash -n personalisation/installer.sh
cd admin
npm ci
npm run typecheck
npx vite build
```

La vérification TypeScript et la compilation des ressources web sont faites sur les sources personnalisées. Les tests vérifient notamment le refus d’écraser une installation, les téléchargements contrôlés par empreinte, les fichiers privés, les archives avec chemins sortants et le redémarrage après une copie interrompue. Une restauration Docker complète doit encore être essayée sur une machine ou une VM vierge : la session d’édition n’a pas accès au démon Docker de l’hôte. Les scripts ne prétendent pas qu’un test de restauration réel a été effectué.

Les documents PDF et données cartographiques conservent les licences et conditions de leurs éditeurs ; voir les manifestes, notices et attributions. Les modifications du code du projet restent sous la licence Apache 2.0 du dépôt.
