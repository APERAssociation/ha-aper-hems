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

1. **Paramètres → Marketplace → Ajouter à partir d'un lien** (*Add from link*), collez
   `https://github.com/APERAssociation/ha-aper-hems`, puis **Ajouter**. Une connexion à un compte GitHub (gratuit) peut être demandée.
2. Ouvrez **APER HEMS** et touchez **Installer**.

Sur une version plus ancienne, avec HACS : menu ⋮ → **Dépôts personnalisés**, la même adresse, catégorie **Intégration**, puis redémarrez.

### À la main

Copiez le dossier `custom_components/aper_hems` dans le dossier `custom_components` de votre configuration
Home Assistant, puis redémarrez Home Assistant.

## Configuration

1. **Paramètres → Appareils et services → Ajouter une intégration → APER HEMS**.
2. **Commencer avec ma clé API seulement** (recommandé) : l'APER vous propose ensuite la configuration, que vous vérifiez et acceptez
   écran par écran (⚙ → Configuration proposée par l'APER). Ou choisissez vous-même tous les capteurs.
3. Les réglages se modifient par **⚙** (consommateurs, bornes, voitures, batteries…) et par **⋮ → Reconfigurer** (mesures de la maison).

Une seconde installation dans le même Home Assistant est une installation de test : elle lit et envoie, sans planning, pilotage ni alerte.

## Données envoyées

Vers `aper-association.ch`, avec votre clé API :

- les valeurs des capteurs que vous avez choisis et la météo de votre domicile, par quart d'heure ; en direct pendant que votre Cockpit
  est ouvert ; l'état des bornes, voitures et batteries que vous avez configurées ; ce que le plugin a commandé, et pourquoi ;
- les noms des intégrations et des marques d'énergie installées (une liste fixe, et celles des entités choisies dans les réglages), et si elles
  fonctionnent, pour « Mes appareils » du Cockpit ;
- **seulement si vous le demandez** (« Montrer mes entités à l'APER »), pendant la durée que vous choisissez, 24 heures au plus : vos entités
  d'énergie et leurs valeurs, le nom des autres entités utiles à la configuration (la valeur de l'une d'elles seulement si l'APER la demande)
  et, si vous cochez la case, vos réglages sans la clé API. La liste est montrée avant l'envoi. Personnes, position, téléphones, caméras,
  alarme, serrures et présence sont exclus. L'APER garde la description des entités choisies pour votre configuration, jamais leurs valeurs.

L'APER ne peut rien changer dans votre Home Assistant : une configuration proposée n'est appliquée que si vous l'acceptez.
Pour vous éviter de les chercher, l'adresse dans votre réseau (par exemple 192.168.1.42) des appareils d'énergie de la page « Mes appareils » du Cockpit
est envoyée au site : onduleur, batterie, borne, compteur, prises connectées, climatisation. Elle est lue dans ce que Home Assistant sait déjà ; les autres appareils du réseau
(téléphones, ordinateurs, caméras…) ne sont jamais envoyés.

Votre position ne quitte Home Assistant que vers Open-Meteo, arrondie à environ 1 km, pour obtenir la météo et, si vous avez dessiné vos panneaux dans le Cockpit, le soleil attendu sur votre toit (avec sa pente et sa direction).

Prévision solaire : les capteurs choisis dans « Champs solaires » (par exemple Open-Meteo Solar Forecast) sont toujours utilisés en premier. Sans eux, le plugin calcule la prévision d'après les panneaux dessinés dans le Cockpit, avec le même calcul que [Open-Meteo Solar Forecast](https://github.com/rany2/open-meteo-solar-forecast) (licence MIT, Klaas Schoute et Rany). Une fois par jour, il la corrige avec ce que vos panneaux ont vraiment produit ces 30 derniers jours, heure par heure : pertes, ombres et saisons sont ainsi prises en compte.

Météo : données [Open-Meteo.com](https://open-meteo.com/) (CC BY 4.0), demandées par votre Home Assistant.
