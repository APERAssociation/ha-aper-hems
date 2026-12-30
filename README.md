# APER HEMS pour Home Assistant

Intégration Home Assistant des membres de l'[APER](https://aper-association.ch). Elle envoie chaque quart d'heure
les mesures de votre installation au Cockpit APER HEMS :

- production solaire, import et export réseau, charge et décharge de la batterie, niveau de batterie
  (la consommation de la maison est calculée par le Cockpit) ;
- les consommateurs que vous choisissez (pompe à chaleur, chauffe-eau, borne de recharge…).

Pendant que l'onglet **Live** de votre Cockpit est ouvert, les valeurs instantanées sont aussi transmises en direct.
C'est Home Assistant qui ouvre la connexion vers le Cockpit : aucun accès à votre Home Assistant n'est donné,
et il n'a pas besoin d'être accessible depuis Internet.

Les trous (Home Assistant éteint, coupure Internet) sont comblés automatiquement à partir de l'historique de
Home Assistant, jusqu'à 45 jours en arrière.

## Prérequis

- Être membre de l'APER, avec un compte actif sur [aper-association.ch](https://aper-association.ch).
- Une **clé API** personnelle, fournie par l'APER.
- Des capteurs de puissance (W, kW) ou des compteurs d'énergie (Wh, kWh) dans Home Assistant.

## Installation

### Avec le Marketplace de Home Assistant (2026.11 et plus récent ; il remplace HACS)

1. **Paramètres → Marketplace → Parcourir**, cherchez `APER HEMS`.
2. Ouvrez **APER HEMS** et touchez **Installer**.

Il n'apparaît pas encore ? **Ajouter grâce à un lien** (*Add from link*), collez `https://github.com/APERAssociation/ha-aper-hems`, puis
**Ajouter**. Une connexion à un compte GitHub (gratuit) peut alors être demandée.

Sur une version plus ancienne, avec HACS : cherchez aussi `APER HEMS`, installez-le, puis redémarrez.

### À la main

Copiez le dossier `custom_components/aper_hems` dans le dossier `custom_components` de votre configuration
Home Assistant, puis redémarrez Home Assistant.

## Configuration

1. **Paramètres → Appareils et services → Ajouter une intégration → APER HEMS**.
2. **Commencer avec ma clé API seulement** (recommandé) : l'APER vous propose ensuite la configuration, que vous vérifiez et acceptez
   écran par écran (⚙ → Configuration proposée par l'APER). Ou choisissez vous-même tous les capteurs.
3. Les réglages se modifient par **⚙** (consommateurs, bornes, voitures, batteries…) et par **⋮ → Reconfigurer** (mesures de la maison).

Une seconde installation dans le même Home Assistant est une installation de test : elle lit et envoie, sans planning, pilotage ni alerte.

## Capteurs

Le plugin crée ses capteurs dans l'appareil « APER HEMS ». Ils ont un identifiant unique : vous pouvez les renommer et les ranger dans une pièce.

| Capteur (nom d'origine) | Ce qu'il montre |
|---|---|
| `sensor.aper_hems_planning` | D'où la maison prend son énergie dans le quart d'heure en cours : `charge_grid`, `grid_only`, `solar`, `discharge` ou `none`. L'attribut `planning` donne les 24 heures à venir. |
| `sensor.aper_hems_planning_action` | L'action de la batterie, avec des mots prêts pour une automatisation. |
| `sensor.aper_hems_planning_car` | Ce que fait la voiture : `charge`, `wait` ou `none`, avec le courant et les phases. |
| `sensor.aper_hems_commandes` | La dernière commande de la batterie, et pourquoi. |
| `sensor.aper_hems_commandes_borne` | La dernière commande de la borne, et pourquoi. |
| `sensor.aper_hems_prevision_solaire` | La production solaire prévue aujourd'hui (kWh), et demain en attribut. |

## Pilotage

**Rien n'est piloté après l'installation.** Le pilotage de la batterie et celui des bornes se règlent séparément, dans les options (**⚙**). Chacun a un
**mode test, activé au départ** : aucune commande n'est envoyée, et ce qui l'aurait été est écrit dans le capteur de commandes. Sans planning récent (30 minutes),
la batterie revient à l'autoconsommation et la borne n'est plus commandée. Le plugin ne commande jamais la voiture elle-même.

### Batterie

Vous choisissez l'entité qui porte le mode de votre batterie (`input_select` ou `select`) et l'option qui correspond à chaque cas : charger sur le réseau,
garder son énergie, autoconsommation. À chaque quart d'heure, le plugin met cette entité sur l'option du planning, seulement quand elle change. Votre propre
automatisation règle ensuite l'onduleur. Une batterie pleine ne reste pas en charge sur le réseau.

### Bornes de recharge

| Marque | Ce que le plugin commande |
|---|---|
| **Wallbox** | L'interrupteur de charge et le courant maximal de la borne. |
| **Easee** | Les actions de l'intégration Easee : pause et reprise, limite dynamique, et mode de phases d'une borne réglée sur « Mono/Tri ». |

Les autres marques peuvent être mesurées, mais ne sont pas pilotées. Quand le pilotage est activé et le mode test désactivé :

- la recharge démarre quand le planning le dit, ou quand le surplus solaire suffit ;
- **une recharge que vos réglages ne veulent pas est arrêtée, à nouveau chaque minute, même si elle a été lancée à la main.** Pour charger quand même, choisissez « Tout de suite » dans le Cockpit ;
- le courant est réglé chaque minute, et baissé aussitôt si la maison approche de la limite de votre raccordement ;
- les phases d'une Easee peuvent changer pendant une recharge pilotée. Son mode d'avant est noté, puis remis exactement. S'il est illisible, ses phases ne sont jamais changées. Il est remis aussi quand le plugin est supprimé pendant une recharge.

### Tester la borne

L'action `aper_hems.test_charger` (**Outils de développement → Actions**, « Tester la borne ») pilote **vraiment** la borne, voiture branchée et pas en charge :
courant minimal, démarrage, courant plus fort, retour au minimum, arrêt. Une Easee réglée sur « Mono/Tri » est essayée en monophasé puis en triphasé. Le courant et le mode de phases d'avant
sont ensuite remis. Le champ facultatif `charger` est le nom de la borne dans le plugin (vide : la première). Le rapport arrive dans une notification après 2 à 6 minutes.

## Notifications

- **Dans Home Assistant** : démarrages, arrêts, changements de phases et refus de la borne. Elles se désactivent dans « Pilotage des bornes ».
- **Sur tous les téléphones qui ont l'application Home Assistant** (`notify.mobile_app_…`) : voiture branchée et prochaine recharge, recharge terminée ou refusée par la voiture,
  borne branchée sans voiture connue, et annonces de l'APER. Des boutons permettent de changer le réglage de la recharge ou de dire quelle voiture est branchée. Pour ne plus les recevoir sur un téléphone,
  coupez les notifications de l'application Home Assistant sur ce téléphone.

## Données envoyées

Vers `aper-association.ch`, avec votre clé API :

- les valeurs des capteurs que vous avez choisis et la météo de votre domicile, par quart d'heure ; en direct pendant que votre Cockpit
  est ouvert ; l'état des bornes, voitures et batteries que vous avez configurées ; ce que le plugin a commandé, et pourquoi ;
- **seulement si vous cochez la case** « Mes appareils » (à l'installation avec la clé seule, ou dans les options ; jamais cochée d'avance) : les noms des intégrations
  et des marques d'énergie installées (une liste fixe, et celles des entités choisies dans les réglages), si elles fonctionnent, et l'adresse dans votre réseau
  (par exemple 192.168.1.42) des appareils d'énergie de la page « Mes appareils » du Cockpit : onduleur, batterie, borne, compteur, prises connectées, climatisation.
  Elle est lue dans ce que Home Assistant sait déjà ; les autres appareils (téléphones, ordinateurs, caméras…) ne sont jamais envoyés ;
- **seulement si vous le demandez** (« Montrer mes entités à l'APER »), pendant la durée que vous choisissez, 24 heures au plus : vos entités
  d'énergie et leurs valeurs, le nom des autres entités utiles à la configuration (la valeur de l'une d'elles seulement si l'APER la demande)
  et, si vous cochez la case, vos réglages sans la clé API. La liste est montrée avant l'envoi. Personnes, position, téléphones, caméras,
  alarme, serrures et présence sont exclus. L'APER garde la description des entités choisies pour votre configuration, jamais leurs valeurs.

L'APER ne peut rien changer dans votre Home Assistant : une configuration proposée n'est appliquée que si vous l'acceptez.

Votre position ne quitte Home Assistant que vers Open-Meteo, arrondie à environ 1 km, pour obtenir la météo et, si vous avez dessiné vos panneaux dans le Cockpit, le soleil attendu sur votre toit (avec sa pente et sa direction).

Prévision solaire : les capteurs choisis dans « Champs solaires » (par exemple Open-Meteo Solar Forecast) sont toujours utilisés en premier. Sans eux, le plugin calcule la prévision d'après les panneaux dessinés dans le Cockpit, avec le même calcul que [Open-Meteo Solar Forecast](https://github.com/rany2/open-meteo-solar-forecast) (licence MIT, Klaas Schoute et Rany). Une fois par jour, il la corrige avec ce que vos panneaux ont vraiment produit ces 30 derniers jours, heure par heure : pertes, ombres et saisons sont ainsi prises en compte.

Météo : données [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0), demandées par votre Home Assistant.
