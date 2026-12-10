# Restaurer Nomad entièrement hors ligne

Sauvegarde privée créée le 10/12/2026 : **nomad-20261210-085342**.
Nomad 1.35.3-fr.1, Kolibri 0.19.5, Homebox 0.27.1 ; personnalisations françaises et cartes conservées.

## Éléments indispensables

Conserver ce dossier entier sur un autre disque : `donnees.tar`, `images.tar`,
`manifest.json`, `migration.py`, `verification.json`, `restaurer.sh`, les empreintes,
`prerequis-offline/`, ce guide et `RAPPORT-MISE-A-JOUR.json`.
Le lot public Docker ne remplace pas la sauvegarde : celle-ci contient les cartes,
les contenus, les comptes, leurs mots de passe et l’inventaire Homebox.
Le dossier contient des secrets : ne jamais le publier sur GitHub.
Une copie sur le disque actuel ne protège pas contre la panne de ce disque.

## Machine de remplacement

Ubuntu **26.04 amd64** déjà installé, compte administrateur avec sudo. Python 3 est fourni par le lot.
Prévoir 150 Gio libres pour l’installation, en plus de la place de cette sauvegarde.
Docker peut être absent ; aucun accès Internet n’est nécessaire.
La destination doit être vide et aucun conteneur Nomad ne doit exister.
Ne pas tester la restauration sur la machine Nomad active.

## Vérifier et installer les prérequis

Copier la sauvegarde sur un support disponible, déconnecter Internet, puis adapter :

```bash
SAUVEGARDE='/var/backups/nomad/nomad-20261210-085342'
INSTALLATION='/opt/project-nomad'
NOUVELLE_IP='192.168.1.228'
sudo sh -c 'cd "$1" && sha256sum -c SHA256SUMS && sha256sum -c SHA256SUMS-COMPLEMENTS' sh "$SAUVEGARDE"
sudo bash "$SAUVEGARDE/prerequis-offline/installer-hors-ligne.sh"
sudo docker version
sudo docker compose version
sudo systemctl is-enabled docker
```

Le lot contient 119 paquets (134.37 Mo).
Il a été collecté dans les dépôts Ubuntu signés, puis installé réellement dans une
VM Ubuntu sans Docker, avec les accès Internet bloqués. L’installateur vérifie les
empreintes et n’utilise que les fichiers locaux. Ne pas utiliser `apt update`,
`docker pull`, `git clone` ou un script distant pendant la restauration.

## Restaurer les applications et leurs données

<!-- simulation:restauration -->
```bash
sudo python3 "$SAUVEGARDE/migration.py" restaurer "$SAUVEGARDE" --ancien-hote 192.168.1.228 --nouvel-hote "$NOUVELLE_IP" --installation "$INSTALLATION"
```

L’outil vérifie les archives, refuse une destination non vide, charge les images
locales, extrait les données et redémarre les applications sans téléchargement.
Les comptes et mots de passe sont ceux enregistrés au moment de la sauvegarde.
Si une empreinte ou une dépendance échoue, arrêter et conserver le message.
Ne pas supprimer une installation existante pour contourner un refus.

## Contrôler la reprise, Internet toujours coupé

- Nomad : `http://ADRESSE:8080`, tableau de bord en français.
- Cartes : ouvrir Paris à fort zoom, puis les chemins et le relief à Chamonix.
- Kiwix : `http://ADRESSE:8090`, 44 archives dont 35 anglaises ; ouvrir un article français et un anglais.
- Kolibri : `http://ADRESSE:8310`, connexion avec un compte existant et lecture d’un cours.
- Homebox : `http://ADRESSE:8470`, connexion et vérification de l’inventaire.
- Redémarrer la machine de remplacement et vérifier de nouveau ces applications et les cartes.

Les conteneurs utilisent une politique de redémarrage automatique et Docker est
activé au démarrage. La réservation DHCP doit être adaptée au matériel de la
machine de remplacement si l’adresse 192.168.1.228 doit être conservée.
Ne pas allumer deux machines avec cette même adresse.

## Contrôles effectués pour cette sauvegarde

`RAPPORT-MISE-A-JOUR.json` décrit les versions installées, les contrôles HTTP,
les comptes et l’inventaire conservés, les empreintes de l’archive IGN, le relief,
les contenus et le démarrage automatique configuré. `verification.json` contrôle
les fichiers essentiels et l’intégrité des bases SQLite extraites de l’archive.
Les archives principales sont couvertes par SHA-256 ; les compléments aussi.
`prerequis-offline/TEST-HORS-LIGNE.json` décrit le test réel des prérequis sans Internet.

Ce contrôle ne prétend pas avoir restauré intégralement cette nouvelle sauvegarde
ni redémarré la machine active. Le test complet du 2 décembre concernait la
sauvegarde précédente et les versions précédentes ; il reste un test historique.
Une restauration intégrale de cette sauvegarde exige une machine de remplacement
ou une VM avec suffisamment d’espace, sans toucher à la production.

## Rapports publics et historique

- [Contrôle après redémarrage du 10 décembre](../validation/VERIFICATION-APRES-REDEMARRAGE-20261210.json) : nouveau noyau 7.0.0-48, quatre applications accessibles, lecture de la carte IGN et du relief.
- [Installation réelle des prérequis sans Internet](../validation/PREREQUIS-HORS-LIGNE-20261210.json).
- [Cartes et pages locales avec Internet bloqué dans le navigateur](../validation/CARTES-HORS-LIGNE-20261210.json).
- [Bilan public de la sauvegarde](../validation/SAUVEGARDE-20261210.json).
- [Ancienne procédure du 2 décembre](RESTAURATION-20261202.md), conservée pour la sauvegarde précédente.

Le contrôle après redémarrage porte sur la machine de production, pas sur une restauration du nouveau snapshot. Les chemins de sauvegarde sont des exemples à adapter à son support.
