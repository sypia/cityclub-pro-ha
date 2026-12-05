"""Constantes de l'intégration CityClub pro."""

DOMAIN = "cityclub_pro"

CONF_URL = "url"
CONF_CLE = "cle"
CONF_WEBHOOK_ID = "webhook_id"
CONF_ENTITES = "entites"      # entités dont l'état est affiché sur la page Salle du site
CONF_AVANCE = "avance"        # minutes de chauffage avant le début d'une séance
CONF_MATRICE = "matrice"      # adresse IP de la matrice HDMI (vide : pas de pilotage)
CONF_CP750 = "cp750"          # adresse IP du processeur son Dolby CP750 (vide : pas de pilotage)

URL_DEFAUT = "https://pro.cityclubpully.ch"
AVANCE_DEFAUT = 90
INTERVALLE_MINUTES = 5
CP750_DEFAUT = "10.112.217.16"
CP750_PORT = 61408
MATRICE_DEFAUT = "10.112.217.124"
MATRICE_PORT = 23

EVENEMENT_ACTION = "cityclub_pro_action"
