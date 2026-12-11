# Sauvegarde et reprise entièrement hors ligne

Ce dossier rassemble les outils et résultats publics de la reprise de Nomad. Il ne contient aucune sauvegarde privée, base utilisateur, clé SSH ou image Docker des applications.

- [Procédure complète](documentation/RESTAURATION.md).
- [Test réel des prérequis sans Internet du 10 décembre](validation/PREREQUIS-HORS-LIGNE-20261210.json).
- [Contrôle de la production après redémarrage](validation/VERIFICATION-APRES-REDEMARRAGE-20261210.json).
- [Cartes et pages locales avec Internet bloqué dans le navigateur](validation/CARTES-HORS-LIGNE-20261210.json).
- [Bilan de la nouvelle sauvegarde](validation/SAUVEGARDE-20261210.json).
- [Restauration intégrale historique du 2 décembre](validation/RESTAURATION-HORS-LIGNE-20261202.json).
- [Inventaire des 119 paquets](hors-ligne/prerequis-offline/PAQUETS.json) et [empreintes](hors-ligne/prerequis-offline/SHA256SUMS-PAQUETS).
- [Kiwix restauré](validation/KIWIX-HORS-LIGNE-20261202.json) et [cartes hors ligne](validation/CARTES-HORS-LIGNE-20261202.json).

## Lot de paquets public

La [version nomad-fr-hors-ligne-2026-12-10](https://github.com/stephen-kobe/project-nomad/releases/tag/nomad-fr-hors-ligne-2026-12-10) fournit le [lot hors ligne](https://github.com/stephen-kobe/project-nomad/releases/download/nomad-fr-hors-ligne-2026-12-10/nomad-prerequis-offline-ubuntu-26.04-amd64-20261210.tar.gz) (134 316 440 octets, environ 134 Mo) et son fichier [SHA256SUMS](https://github.com/stephen-kobe/project-nomad/releases/download/nomad-fr-hors-ligne-2026-12-10/SHA256SUMS). Les `.deb` ne sont pas ajoutés à l’historique Git. La sauvegarde privée contient déjà ce lot.

Télécharger et vérifier le lot avant une panne, l’extraire puis conserver le dossier `prerequis-offline` avec la sauvegarde. Sur Ubuntu 26.04 amd64 de remplacement, sans Internet :

```bash
sudo bash /CHEMIN/prerequis-offline/installer-hors-ligne.sh
```

L’installateur refuse une machine où des conteneurs Nomad existent déjà. Il contrôle les empreintes et utilise uniquement les paquets locaux, sans dépôt en ligne, sans téléchargement et sans suppression de paquets. Les paquets conservent leurs licences et fichiers de copyright ; la licence du dépôt ne les remplace pas.

Le lot du 10 décembre inclut la famille util-linux nécessaire pour mettre à niveau les dépendances exactes d’une image Ubuntu antérieure sans suppression de paquets. Le test d’installation du lot est distinct du test de restauration intégrale historique ; la restauration intégrale du nouveau snapshot n’a pas été rejouée.

L’[ancienne version du 2 décembre](https://github.com/stephen-kobe/project-nomad/releases/tag/nomad-fr-hors-ligne-2026-12-02) reste disponible avec son [bilan de téléchargement](validation/TELECHARGEMENT-LOT-20261202.json).

Le lot a été publié le 11 décembre 2026. Son téléchargement intégral sans authentification a été vérifié : taille et empreinte SHA-256 conformes au fichier publié et à l’archive locale. Voir le [bilan de téléchargement](validation/TELECHARGEMENT-LOT-20261211.json).

## Tests et préparation

Test synthétique de la procédure, sans sauvegarde privée :

```bash
python3 -m unittest discover -s personalisation/reprise/documentation -p test_simulation.py
```

`documentation/simulation-restauration.py` vérifie les archives, extrait les données dans un dossier isolé et simule Docker. Le test réel utilise les outils du dossier `hors-ligne`.

Pour recréer l’environnement de test, sur une machine de préparation Ubuntu 26.04 amd64 avec accès KVM :

1. Exécuter `preparer.py` : collecte dans les dépôts Ubuntu signés avec état de paquets vide, et téléchargement d’une image officielle signée.
2. Extraire `outils/debs/*.deb` avec `dpkg-deb -x` dans `outils/root/`.
3. Lancer `vm_control.py`, attendre `cloud-init`, confirmer l’absence de Docker puis arrêter la VM avec `vm_control.shutdown()`.
4. Exécuter `tester_paquets.py`, puis `empreintes_kit.py` pour finaliser le lot après son test.
5. Lancer `tester_restauration_complete.py` avec les droits administrateur. Il utilise la sauvegarde privée de référence, un partage en lecture seule et une VM sans Internet. Prévoir au moins 105 Gio libres ; le test peut durer plus d’une heure. Après réussite, le disque virtuel est supprimé.

Les chemins par défaut du test complet et des scripts de publication documentaire correspondent à l’installation de référence ; les adapter pour une autre sauvegarde. L’état du test est dans `/var/tmp/nomad-offline-restore-status.json`. Les outils, disques virtuels, clés, données et journaux privés restent hors Git. La préparation utilise Internet en amont ; la restauration avec le lot conservé n’en nécessite pas.

`migration_complete.py` conserve l’outil de transfert depuis une ancienne machine. Examiner son plan avant toute opération :

```bash
python3 personalisation/reprise/migration_complete.py --source ANCIENNE_IP --destination NOUVELLE_IP --plan
```

Ne pas lancer une migration sur l’installation active pour simplement tester une sauvegarde.
