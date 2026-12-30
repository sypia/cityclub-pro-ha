"""Constantes de l'intégration CityClub pro."""

DOMAIN = "cityclub_pro"

CONF_URL = "url"
CONF_CLE = "cle"
CONF_WEBHOOK_ID = "webhook_id"
CONF_ENTITES = "entites"      # entités dont l'état est affiché sur la page Salle du site
CONF_MATRICE = "matrice"      # adresse IP de la matrice HDMI (vide : pas de pilotage)
CONF_CP750 = "cp750"          # adresse IP du processeur son Dolby CP750 (vide : pas de pilotage)
CONF_TMS = "tms"              # adresse du TMS CinemaNext (vide : la lecture vient du site, via les relais du Mac mini)
CONF_TMS_COMPTE = "tms_compte"
CONF_TMS_MDP = "tms_mdp"
CONF_TMS_LECTURE = "tms_lecture"   # secondes entre deux lectures de l'état de lecture
CONF_TMS_LISTE = "tms_liste"       # minutes entre deux lectures de la liste des CPL

URL_DEFAUT = "https://pro.cityclubpully.ch"
AVANCE_DEFAUT = 120           # minutes avant une séance : chauffage, ventilation, chauffe-eau
APRES_DEFAUT = 30             # minutes après une séance
CAPACITE = 209                # places de la salle
INTERVALLE_MINUTES = 5
CP750_DEFAUT = "10.112.217.16"
CP750_PORT = 61408
MATRICE_DEFAUT = "10.112.217.124"
MATRICE_PORT = 23
TMS_DEFAUT = "10.112.217.254"
TMS_LECTURE_DEFAUT = 30
TMS_LISTE_DEFAUT = 15

EVENEMENT_ACTION = "cityclub_pro_action"
