# Restaurer complètement Nomad

Document préparé le 1er décembre 2026 et révisé le **2 décembre 2026** pour la sauvegarde **nomad-20261201-175020**.

**Objectif : effectuer toute la remise en service sans accès Internet.** Le réseau local peut rester disponible. Les supports de récupération doivent être préparés et vérifiés avant une panne. La sauvegarde des données Nomad et les supports nécessaires à l’installation du système sont deux éléments distincts.

## 1. Ce que cette sauvegarde permet de récupérer

La sauvegarde représente les données au moment de la copie du 1er décembre 2026, et non les modifications faites ensuite.

| Élément | Contenu conservé |
| --- | --- |
| Nomad | Configuration, base MySQL, comptes applicatifs et secrets nécessaires au fonctionnement |
| Cartes | Fonds de carte, carte IGN nationale, rues, chemins, bâtiments, relief, courbes, bibliothèques et polices locales |
| Kiwix | 44 archives ZIM, dont 35 archives anglaises et 9 françaises |
| Kolibri | Base, comptes, progression enregistrée et contenus téléchargés |
| Homebox | Base, comptes, inventaire et fichiers associés présents à la sauvegarde |
| Applications | Images Docker et paramètres des conteneurs sauvegardés |

Les comptes sont conservés avec leurs mots de passe existants. Cette sauvegarde ne crée pas de nouveaux identifiants. Le compte Ubuntu de la machine, ses mots de passe, le système d’exploitation, Docker et la réservation DHCP du routeur ne sont pas sauvegardés par cet outil.

Caractéristiques relevées dans le manifeste :

- Architecture requise : **x86_64**.
- Date de création du manifeste : **2026-12-01T17:05:00Z**.
- Taille des archives principales : **97.61 Go** (90.90 Gio).
- Données à extraire : **89.33 Gio**, auxquelles s’ajoute l’espace des images Docker chargées.
- Carte IGN : **8 050 449 145 octets** ; **291 584 tuiles de relief** au total.

## 2. Fichiers à conserver ensemble

| Fichier | Rôle |
| --- | --- |
| `prerequis-offline/` | Paquets Ubuntu, Docker et dépendances pour installer les prérequis sans Internet |
| `RAPPORT-RESTAURATION-HORS-LIGNE.json` | Test réel de restauration avec Internet bloqué et redémarrage |
| `donnees.tar` | Données persistantes, cartes, bases et configuration de l’installation |
| `images.tar` | Images des applications, pour éviter de les retélécharger |
| `manifest.json` | Architecture, empreintes, paramètres Docker et chemins d’origine |
| `verification.json` | Inventaire et résultats de contrôle de la sauvegarde |
| `migration.py` | Outil autonome d’export et de restauration ; Python standard uniquement |
| `restaurer.sh` | Raccourci de restauration, à lancer avec `sudo bash` |
| `SHA256SUMS` | Empreintes des fichiers initiaux de la sauvegarde |
| `RESTAURATION.md` | Ce document, qui complète et précise `RESTAURATION.txt` |
| `simulation-restauration.py` | Programme du test isolé décrit à la section 10 |
| `RAPPORT-SIMULATION.json` | Résultat daté du test, créé après son exécution |
| `SHA256SUMS-RESTAURATION` | Empreintes du document et des fichiers de simulation |

Le dossier contient des comptes et des secrets. Le conserver privé, avec ses permissions restrictives. Ne pas publier le manifeste, les bases ou les archives. Sur cette machine, utiliser `sudo` pour lire le dossier. Copier **le dossier entier** sur un autre disque : la copie locale ne protège pas contre une panne du disque actuel. Après un transfert, vérifier les empreintes sur le support de destination.

## 3. Partir d’Ubuntu seul, sans Internet

Le point de départ est **Ubuntu 26.04 amd64 déjà installé**, avec un compte disposant de `sudo`. Docker et Compose peuvent être absents. Aucune connexion Internet n’est nécessaire pour les étapes suivantes. Garder le réseau local uniquement pour accéder à Nomad depuis d’autres appareils.

### 3.1 Contenu du lot fourni

Le sous-dossier **`prerequis-offline/` fait partie de cette sauvegarde**. Il contient 100 paquets `.deb` (125.85 Mo), leur inventaire `PAQUETS.json`, les empreintes `SHA256SUMS`, l’installateur `installer-hors-ligne.sh` et le rapport de test `TEST-HORS-LIGNE.json`.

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

## 4. Définir les chemins et l’adresse

Ouvrir un terminal indépendant. Ces variables sont à définir dans **le même terminal** que les commandes suivantes. Adapter `SAUVEGARDE` si le dossier se trouve sur un disque externe ; garder le nom du dossier complet.

```bash
SAUVEGARDE='/var/backups/nomad/nomad-20261201-175020'
INSTALLATION='/opt/project-nomad'
NOUVELLE_IP='192.168.1.228'
```

`192.168.1.228` est l’adresse réservée actuellement sur le routeur. Pour la conserver sur une nouvelle machine, mettre à jour la réservation DHCP avec l’adresse matérielle de la nouvelle carte réseau. Sinon, remplacer `NOUVELLE_IP` par l’adresse réellement attribuée.

Les commandes de restauration ne doivent lancer aucun téléchargement, `docker pull`, `git clone`, `pip install`, ni installation depuis un dépôt en ligne.

L’outil corrige les raccourcis locaux qui pointaient vers l’ancienne adresse `192.168.1.228`. Il ne configure pas le réseau, le routeur ou le pare-feu. Ne pas démarrer deux machines avec la même adresse IP.

## 5. Contrôler la sauvegarde avant toute restauration

Tester les fichiers privés et le dossier de destination :

```bash
sudo test -r "$SAUVEGARDE/manifest.json"
sudo test -r "$SAUVEGARDE/donnees.tar"
sudo test -r "$SAUVEGARDE/images.tar"
sudo test -r "$SAUVEGARDE/migration.py"
sudo docker ps -a --format '{{.Names}}'
sudo ls -ld "$INSTALLATION"
```

L’absence du dossier d’installation est normale sur une machine neuve. S’il existe, il doit être vide. La liste Docker ne doit pas contenir les conteneurs à restaurer, notamment `nomad_admin`, `nomad_mysql`, `nomad_redis`, `nomad_kiwix_server`, `nomad_kolibri_2` ou `nomad_homebox`.

Vérifier les empreintes. Cette lecture intégrale peut prendre plusieurs minutes :

```bash
sudo sh -c 'cd "$1" && sha256sum -c SHA256SUMS' sh "$SAUVEGARDE"
sudo sh -c 'cd "$1" && sha256sum -c SHA256SUMS-RESTAURATION' sh "$SAUVEGARDE"
```

Tous les fichiers doivent être marqués `OK`. Ne pas continuer si une empreinte diffère ou si un fichier manque. `SHA256SUMS` couvre les fichiers initiaux ; le second fichier couvre le présent document et les ajouts de simulation. Une empreinte détecte une différence, mais ne prouve pas l’authenticité d’un support obtenu d’un tiers.

Vérifier les ports sur la machine de remplacement :

```bash
sudo ss -ltnp
```

Les ports de Nomad et des applications doivent être libres, notamment 8080, 8090, 8310 et 8470. D’autres applications sauvegardées peuvent avoir leurs propres ports, décrits dans le manifeste privé.

## 6. Restaurer

**Exécuter cette section uniquement sur la machine de remplacement préparée.** La simulation de la section 10 peut être réalisée sur la machine actuelle sans lancer cette commande de restauration réelle.

<!-- simulation:restauration -->
```bash
sudo python3 "$SAUVEGARDE/migration.py" restaurer "$SAUVEGARDE" --ancien-hote 192.168.1.228 --nouvel-hote "$NOUVELLE_IP" --installation "$INSTALLATION"
```

La commande demande le mot de passe Ubuntu du compte administrateur de la machine de remplacement. Ne pas utiliser ici le mot de passe Kolibri ou Homebox.

Le programme vérifie les archives, charge les images de `images.tar` avec `docker load`, extrait les données, adapte les chemins des volumes, recrée la configuration Compose puis les conteneurs gérés par Nomad. La configuration sauvegardée utilise les images locales et `pull_policy: never` ; Compose est lancé avec `--pull never`. Les autres conteneurs sont créés à partir des images locales sauvegardées. Il ne faut ni reconstruire les images ni chercher une version plus récente pendant la reprise. Il attend la réponse de Nomad et corrige les raccourcis locaux concernés. Les secrets et les paramètres précis restent dans les fichiers privés.

Une exécution réussie se termine par « Installation restaurée. Comptes, données et contenus conservés. » Une erreur n’entraîne pas automatiquement le nettoyage des fichiers ou conteneurs déjà créés. Ne pas relancer à l’aveugle : voir la section 9.

Le raccourci suivant est une alternative, pour la destination par défaut `/opt/project-nomad` :

```bash
sudo bash "$SAUVEGARDE/restaurer.sh" --nouvel-hote "$NOUVELLE_IP"
```

Ne pas exécuter les deux méthodes successivement. Le présent document précise l’usage de `sudo bash` lorsque le dossier de sauvegarde n’est accessible qu’à l’administrateur.

## 7. Vérifier les applications et les données

Vérifier les conteneurs et leurs règles de relance :

```bash
sudo docker ps -a --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
sudo docker inspect --format '{{.Name}} {{.HostConfig.RestartPolicy.Name}} {{.State.Running}}' nomad_admin nomad_mysql nomad_redis nomad_kiwix_server nomad_kolibri_2 nomad_homebox
```

Les six conteneurs attendus doivent être en cours d’exécution. Leurs règles actuelles sont `unless-stopped`. Une application volontairement arrêtée au moment de la sauvegarde peut rester arrêtée : consulter le manifeste pour son état d’origine.

Ouvrir dans un navigateur :

| Application | Adresse si l’IP reste inchangée | Contrôle |
| --- | --- | --- |
| Nomad | <http://192.168.1.228:8080/home> | Tableau de bord et raccourcis |
| Cartes | <http://192.168.1.228:8080/maps> | Bâtiments et rues à fort zoom, sentiers, relief et courbes |
| Kiwix | <http://192.168.1.228:8090/> | Catalogue puis ouverture de plusieurs contenus français et anglais |
| Kolibri | <http://192.168.1.228:8310/> | Connexion avec un compte existant, contenus français et progression |
| Homebox | <http://192.168.1.228:8470/> | Connexion existante, inventaire, étiquettes et pièces jointes |

Remplacer l’IP dans ces adresses si nécessaire. Pour les cartes, actualiser la page avec **Ctrl + Maj + R** et vérifier la case **« Rues, chemins et bâtiments IGN »**. Le détail IGN apparaît à partir du zoom 15 ; les courbes les plus fines utilisent un intervalle d’affichage de 5 m, sans garantie d’exactitude verticale de 5 m.

La carte nationale est stockée dans `storage/maps/france-topo/detail/france-detail.bin`. Son contenu est au format PMTiles ; **conserver le suffixe `.bin`** pour que Nomad ne la détecte pas comme un fond Protomaps classique. Le profil de carte et les ressources locales se trouvent dans le même ensemble `france-topo`.

Comparer les nombres de comptes et de lignes Homebox/Kolibri à `verification.json`, qui contient les totaux de tables relevés dans la sauvegarde. Les éléments ajoutés depuis la sauvegarde ne peuvent pas y figurer.

## 8. Vérifier le hors ligne et le redémarrage

Conserver le réseau local entre le navigateur et Nomad, mais couper uniquement l’accès Internet, par exemple en retirant temporairement la liaison Internet du routeur. Ne pas couper le Wi-Fi local de l’appareil qui doit accéder à Nomad.

Recharger les pages et ouvrir des zones ou contenus différents : carte détaillée d’une ville, sentiers de montagne, contenu Kiwix, ressource Kolibri et fiche Homebox. Les sites externes cités dans les attributions ne sont pas nécessaires à l’affichage des cartes.

Après enregistrement du travail, redémarrer la machine restaurée depuis le menu Ubuntu. Vérifier à nouveau toutes les applications et les cartes. Le simple état `enabled` de Docker ne remplace pas ce test réel.

Un test après redémarrage et un test avec les accès Internet bloqués ont réussi sur la machine source le 1er décembre 2026. Ils doivent être refaits sur la machine restaurée.

## 9. En cas d’erreur

| Symptôme | Action |
| --- | --- |
| `Permission denied` sur la sauvegarde | Employer `sudo` ; ne pas rendre les secrets lisibles à tous |
| `no new privileges` avec sudo | Utiliser un terminal Ubuntu indépendant, et non un terminal lancé depuis l’outil d’assistance |
| Empreinte incorrecte | Arrêter, revérifier le transfert et reprendre depuis une copie intacte |
| Architecture différente | Préparer une machine de même architecture ; ne pas forcer le chargement des images |
| Dossier non vide ou conteneurs déjà présents | Préserver l’existant et utiliser une destination/machine vierge ; ne pas supprimer des données pour contourner le refus |
| Espace insuffisant | Libérer de l’espace ou changer de disque ; ne pas effacer l’unique copie de sauvegarde |
| Port déjà utilisé | Identifier le service avec `ss`, puis résoudre le conflit avant la restauration |
| Nomad ne répond pas | Examiner l’état des conteneurs et les journaux ci-dessous |
| Base MySQL pas encore prête | Attendre puis examiner ses journaux ; ne pas réinitialiser les mots de passe ou la base |
| Cartes absentes | Vérifier le profil, le fichier `.bin`, les montages et recharger entièrement la page |

Commandes de diagnostic, sans effacement :

```bash
sudo docker logs --tail 100 nomad_admin
sudo docker logs --tail 100 nomad_mysql
sudo docker logs --tail 100 nomad_kolibri_2
sudo docker logs --tail 100 nomad_homebox
sudo systemctl status docker --no-pager
```

Après une restauration interrompue, conserver la sauvegarde originale et les journaux. L’outil refusera normalement une nouvelle tentative sur la destination partiellement remplie. La stratégie la plus sûre consiste à recommencer sur une VM ou une machine vierge après analyse. La restauration n’est pas une mise à jour d’une installation active et ne propose pas de retour arrière automatique.

## 10. Simulation de cette procédure

La commande ci-dessous travaille à partir de la sauvegarde réelle. Elle vérifie les empreintes, exécute la commande principale du document avec les opérations Docker remplacées par une simulation, **extrait réellement toutes les données dans un dossier temporaire isolé**, compare les fichiers, les cartes et les bases, puis supprime cette extraction temporaire. Elle ne charge aucune image dans Docker, ne crée aucun conteneur réel, ne modifie aucun raccourci actif et ne redémarre pas la machine.

Le test du 1er décembre a validé l’extraction de Nomad et la simulation de ses opérations Docker. Le test réel du 2 décembre, décrit dans `RAPPORT-RESTAURATION-HORS-LIGNE.json`, couvre désormais l’installation des prérequis, la restauration et le redémarrage sans Internet depuis Ubuntu déjà installé.

Prévoir environ 89.33 Gio supplémentaires pour l’extraction et au moins 10 % de marge. Le dossier temporaire est créé sur le disque de `/var/tmp`, pas dans le dossier temporaire en mémoire `/tmp`.

```bash
sudo python3 "$SAUVEGARDE/simulation-restauration.py" --sauvegarde "$SAUVEGARDE"
```

Le résultat est enregistré dans `RAPPORT-SIMULATION.json`. Ne considérer le test réussi que si son champ `state` vaut `complete`. Le bilan précise ce qui a réellement été testé et ce qui a été simulé.

**Portée du rapport initial :** cette ancienne simulation ne démarrait pas réellement Docker. Le rapport `RAPPORT-RESTAURATION-HORS-LIGNE.json` du 2 décembre documente le test réel distinct, avec installation de Docker, restauration des applications et redémarrage, Internet bloqué. La machine Nomad active n’a pas été modifiée.
