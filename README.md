# CityClub pro pour Home Assistant

Intégration qui relie Home Assistant au site pro du Cinéma CityClub (outil **Salle**).

- **Séances** : calendrier des 7 prochains jours (privées comprises), lu sur le site toutes les 5 minutes.
- **Prochaine séance** : capteur horodaté, avec titre, billets vendus, jauge, rubriques et séance privée en attributs.
- **Sans Internet** : les séances des 7 prochains jours sont gardées sur le disque. Si le site ne répond plus, tout continue avec elles, aussi après un redémarrage ; seuls les billets vendus ne bougent plus (attribut `hors_ligne`).
- **Mode séance** (`binary_sensor.mode_seance`) : allumé de « début − avant » à « fin + après », avec le titre et les spectateurs en attributs. Les minutes se règlent sur l'appareil CityClub (120 avant, 30 après au départ).
- **Projecteur hall** (`binary_sensor.projecteur_hall`) : allumé 30 min avant la séance, éteint 5 min après le début, rallumé 30 min après la fin. Film et concert : 1 h avant, pendant toute la séance, 1 h 30 après.
- **Chauffage demandé** : comme « Mode séance », mais s'arrête à la fin de la séance.
- **Prochain préchauffage** : début de la prochaine période de chauffage.
- **Boutons de la page Salle** : l'intégration crée son propre webhook. Avec Home Assistant Cloud (Nabu Casa), elle crée son adresse publique et l'envoie au site. Chaque appui déclenche l'événement `cityclub_pro_action`.
- **États sur le site** : les entités choisies dans les options sont affichées sur la page Salle.
- **Lecture en cours** (serveur de la salle, lu sur le TMS par le relais cabine) : capteur « Lecture » (en lecture, en pause, arrêté) avec la playlist et le film, et trois heures : « Début du film » (première cue Salle OFF ou RELAX de la playlist), « Générique » (cue Salle DIA ou ON dans la seconde moitié du film, ou marqueur de fin du TMS) et « Fin de la lecture ». Pendant une lecture, l'intégration relit le site chaque minute.
- **TMS en direct** (depuis la 0.5.0, remplace les relais du Mac mini) : dans les options, renseigner l'adresse du TMS, le compte de consultation et son mot de passe. L'intégration lit alors l'état de lecture toutes les 30 s (réglable) et calcule elle-même les capteurs ci-dessus, sans passer par le site ; elle transmet l'état au site (au changement, sinon toutes les 2 min en séance et 4 min au repos). Elle lit aussi la liste des CPL toutes les 15 min (réglable) et l'envoie à la page Copies, seulement si elle est complète. Capteur « Liste des CPL du TMS » : heure de la dernière liste reçue par le site, avec le nombre de CPL et la dernière erreur. Le bouton « Relire le TMS » de la page Copies envoie l'action `tms_relire`, qui relit la liste tout de suite.

Aucun secret n'est dans ce dépôt : l'adresse du site et la clé sont saisies dans Home Assistant.

## Installation (HACS)

1. HACS > menu ⋮ > Dépôts personnalisés : ajouter `https://github.com/sypia/cityclub-pro-ha`, type **Intégration**.
2. Télécharger « CityClub pro », puis redémarrer Home Assistant.
3. Sur le site pro : Salle > Réglages > **Créer la clé**. Copier la clé (affichée une seule fois).
4. Home Assistant : Paramètres > Appareils et services > Ajouter une intégration > **CityClub pro**. Coller la clé.

Home Assistant Cloud doit être connecté pour que les boutons arrivent. Le site garde l'adresse IP d'où Home Assistant l'appelle : c'est ainsi qu'il sait qui est au cinéma.

## Chauffage

La carte Climat de la page Salle règle le chauffage (actions `climat_cible_215`, `climat_force`, `climat_force_1700`, `climat_auto`, `climat_lire`) :

- température des séances : préréglage « confort » de `climate.thermostat_cinema`, gardée jusqu'au prochain changement ;
- séance forcée : `input_boolean.mode_seance_force`, avec une heure de fin facultative, gardée sur le disque (elle s'applique aussi sans Internet ou après un redémarrage).

## Son : Dolby CP750

L'intégration pilote le CP750 en direct, en TCP (port 61408), sans Node-RED :

- appareil « CP750 » : Volume (0 à 10), Entrée (DCP ou HDMI), boutons Volume + et Volume − (0,1 par appui) ;
- relecture toutes les 30 secondes, et juste après chaque commande ;
- adresse réglable dans les options de l'intégration (10.112.217.16 par défaut, vide pour couper) ;
- les boutons du site (actions `cp750_plus`, `cp750_moins`, `cp750_dcp`, `cp750_hdmi`, `cp750_volume_38`) sont exécutés directement.

Désactiver le flux Node-RED du CP750 en même temps : le CP750 n'a peut-être pas envie de deux clients à la fois.

## Matrice HDMI

Même principe que le son, en Telnet (port 23) :

- appareil « Matrice HDMI » : un menu par sortie (Hall, Bar, Salle, Cabine), chacun avec ses entrées permises, et un bouton « Préréglage 1 » ;
- relecture (STATUS) toutes les minutes et juste après chaque commande ;
- adresse réglable dans les options (10.112.217.124 par défaut, vide pour couper) ;
- actions du site : `matrice_hall_03`, `matrice_preset`… ;
- le son et la matrice sont envoyés au site dès qu'ils changent.

Désactiver le flux Node-RED « Matrice HDMI » en même temps.

## Exemples d'automatisations

Bouton de test : notification sur le téléphone (remplacer `notify.mobile_app_ton_telephone` par le service de ton téléphone).

```yaml
alias: CityClub pro – bouton de test
triggers:
  - trigger: event
    event_type: cityclub_pro_action
    event_data:
      action: test
actions:
  - action: notify.mobile_app_ton_telephone
    data:
      title: CityClub pro
      message: "Bouton de test appuyé par {{ trigger.event.data.par }}"
```

Chauffage de la salle (remplacer `climate.salle` par l'entité réelle) :

```yaml
alias: CityClub pro – chauffage des séances
triggers:
  - trigger: state
    entity_id: binary_sensor.cityclub_chauffage_demande
actions:
  - if:
      - condition: state
        entity_id: binary_sensor.cityclub_chauffage_demande
        state: "on"
    then:
      - action: climate.set_hvac_mode
        target: { entity_id: climate.salle }
        data: { hvac_mode: heat }
    else:
      - action: climate.set_hvac_mode
        target: { entity_id: climate.salle }
        data: { hvac_mode: "off" }
```

Les identifiants des entités dépendent de la langue de Home Assistant au moment de l'installation : vérifier dans Paramètres > Entités.

Projecteur du hall : éteint au début du film, rallumé au générique (vérifier les identifiants des entités dans Paramètres > Entités ; ceux-ci sont ceux d'une installation en français) :

```yaml
alias: CityClub pro – projecteur du hall
triggers:
  - trigger: time
    at: sensor.cityclub_debut_du_film
    id: film
  - trigger: time
    at: sensor.cityclub_generique
    id: generique
actions:
  - action: "{{ 'switch.turn_off' if trigger.id == 'film' else 'switch.turn_on' }}"
    target: { entity_id: switch.projecteur_hall }
```
