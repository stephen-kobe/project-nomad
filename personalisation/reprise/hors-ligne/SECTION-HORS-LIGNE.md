## 3. Partir d’Ubuntu seul, sans Internet

Le point de départ est **Ubuntu 26.04 amd64 déjà installé**, avec un compte disposant de `sudo`. Docker et Compose peuvent être absents. Aucune connexion Internet n’est nécessaire pour les étapes suivantes. Garder le réseau local uniquement pour accéder à Nomad depuis d’autres appareils.

### 3.1 Contenu du lot fourni

Le sous-dossier **`prerequis-offline/` fait partie de cette sauvegarde**. Il contient {{PAQUETS}} paquets `.deb` ({{MO}} Mo), leur inventaire `PAQUETS.json`, les empreintes `SHA256SUMS`, l’installateur `installer-hors-ligne.sh` et le rapport de test `TEST-HORS-LIGNE.json`.

Il utilise les paquets Docker fournis par Ubuntu : `docker.io`, `docker-compose-v2`, `containerd` et `runc`. Il ne faut pas les mélanger avec Docker CE. Les dépendances ont été résolues par APT à partir d’un état de paquets vide, dans les dépôts Ubuntu signés. AppArmor, les outils de récupération et les bibliothèques nécessaires sont inclus. L’installateur interdit les téléchargements et la suppression de paquets existants.

Les paquets sont figés pour **Ubuntu 26.04, amd64**. Le test part d’Ubuntu Server cloud **26.04.1 LTS** sans Docker. Une autre version d’Ubuntu ou une installation modifiée avec des paquets incompatibles exige un lot adapté et un nouveau test. Ne pas forcer une suppression ou un changement d’architecture pour contourner un refus.

Les téléchargements de préparation ont été effectués avant la reprise. Ils ne sont jamais une étape de restauration. Conserver le dossier complet de sauvegarde sur un autre disque, y compris le lot, les rapports et ce document.

### 3.2 Installer Docker et les prérequis depuis le support

Déconnecter Internet, brancher le support de récupération et adapter le chemin dans le même terminal :

```bash
SAUVEGARDE='/var/backups/nomad/nomad-20261201-175020'
cat /etc/os-release
dpkg --print-architecture
sudo bash "$SAUVEGARDE/prerequis-offline/installer-hors-ligne.sh"
```

L’installateur vérifie Ubuntu et l’architecture, refuse d’agir si des conteneurs Nomad existent déjà, contrôle les empreintes, copie les paquets dans le cache APT local puis installe uniquement ces fichiers avec `--no-download` et sans dépôts configurés pour cette commande. Il active le démarrage automatique de Docker. Aucun `apt update`, script distant ou téléchargement d’image n’est requis.

Vérifier ensuite :

```bash
python3 --version
sudo docker version
sudo docker compose version
sudo systemctl is-enabled docker
sudo systemctl is-active docker
```

Ne pas utiliser `docker run hello-world` : l’image de démonstration n’est pas incluse et pourrait déclencher une tentative de téléchargement. Les images des applications Nomad seront chargées depuis `images.tar` à la section 6.

Si une empreinte, une dépendance ou un contrôle du système échoue, arrêter et conserver le message. Ne pas essayer de compléter le lot depuis Internet pendant la panne et ne pas retirer des paquets au hasard. Le lot doit être préparé pour cette machine avant la reprise.

### 3.3 Espace disque et destination

Prévoir au moins **150 Gio libres pour l’installation**, hors sauvegarde et lot de paquets. Si la sauvegarde est copiée sur le même disque, elle occupe en plus environ 90.90 Gio. Un disque de 500 Go donne une marge confortable pour Ubuntu, la sauvegarde et les applications.

La destination doit être vide et aucun conteneur Nomad ne doit déjà exister. Ne pas supprimer l’installation actuelle pour contourner ces refus : utiliser une machine de remplacement ou une VM prévue pour la reprise.

### 3.4 Validation réelle hors ligne

Le fichier `RAPPORT-RESTAURATION-HORS-LIGNE.json` décrit le test effectué : Ubuntu sans Docker, installation du lot local, chargement des images, restauration complète des données, démarrage des applications et contrôle après redémarrage. Le réseau sortant de la VM est bloqué (`QEMU restrict=on`) et des essais de connexion externe doivent échouer.

Ce rapport est distinct de `RAPPORT-SIMULATION.json`, qui décrit l’ancien test où Docker était simulé. Le nouveau test utilise réellement Docker et les applications. Sa portée reste la version d’Ubuntu et le matériel virtuel indiqués dans le rapport ; il ne valide pas des périphériques particuliers absents de la VM.
