# Suivi scolaire pour Pronote — Home Assistant

Intégration Home Assistant **non officielle** pour suivre la scolarité d'un élève depuis **PRONOTE** : emploi du temps, cours annulés et profs absents, devoirs, notes, moyennes, absences, retards et menu de la cantine.

> ⚠️ Projet indépendant, **sans lien avec Index Éducation** (éditeur de PRONOTE). PRONOTE n'a pas d'API publique : l'intégration s'appuie sur la bibliothèque [pronotepy](https://github.com/bain3/pronotepy) (MIT) et peut cesser de fonctionner si PRONOTE change. Compatible avec les serveurs PRONOTE 2026 (nouveau format de connexion de septembre 2026).

## Ce que ça apporte

| Entité | Contenu |
|---|---|
| Calendrier « Emploi du temps » | 3 semaines de cours ; cours annulés préfixés ❌ avec le motif (« Prof. absent »…), devoirs surveillés 📝 |
| Devoirs à faire | nombre + liste (matière, date, énoncé, fait/pas fait) |
| Devoirs pour le prochain jour de cours | idem, pour le prochain jour où l'élève a cours |
| Dernière note | note, coefficient, moyenne de la classe + 15 dernières notes |
| Moyenne générale | moyenne de la période + détail par matière (élève / classe), avec toutes les notes de la période (date, note, barème, coefficient, moyenne de la classe) |
| Absences / Retards (période) | nombre, non justifiés, détail et motifs |
| Contrôles des 7 prochains jours | d'après l'emploi du temps |
| Menu de la cantine | si l'établissement le publie |

**Événements** (pour vos automatisations) :
- `pronote_leger_changement` : un cours des 8 prochains jours est annulé, modifié ou ajouté ;
- `pronote_leger_nouveau` : nouvelle note, absence, retard ou devoir (`type` = `note`, `absence`, `retard`, `devoir`).

**Service** : `pronote_leger.actualiser` force un relevé.

## Pourquoi celle-ci

- **Fonctionne avec PRONOTE 2026** (les intégrations basées sur d'anciennes versions de pronotepy échouent avec `CryptoError` / `KeyError: 'onload'`).
- **Sobre** : 3 relevés par jour (6h10, 12h10, 17h10), pas d'interrogation permanente.
- **Robuste** : cache local — si PRONOTE ne répond pas, les dernières données restent disponibles ; une semaine d'emploi du temps non publiée ne fait pas tout échouer ; chaque rubrique (notes, menus…) est indépendante.
- **Connexion par QR code** : aucun mot de passe enregistré, seulement un jeton renouvelé à chaque connexion.
- **Plusieurs enfants, plusieurs établissements** : un enfant au collège et un au lycée, ou deux dans le même collège, chacun avec ses entités (voir ci-dessous).
- **Reconnexion guidée** : si PRONOTE révoque l'accès (jeton expiré, panne, appareils déconnectés), Home Assistant demande un nouveau QR code, sans perdre l'historique ni les automatisations.

## Installation (HACS)

1. HACS → Intégrations → ⋮ → **Dépôts personnalisés** → ajoutez `https://github.com/SteevenR/ha-suivi-scolaire-pronote`, catégorie *Intégration*.
2. Installez **Suivi scolaire pour Pronote**, puis redémarrez Home Assistant.
3. Paramètres → Appareils et services → **Ajouter une intégration** → *Suivi scolaire pour Pronote*.

### Connexion par QR code (recommandée)

1. Ouvrez PRONOTE sur ordinateur (directement ou via l'ENT), compte parent ou élève.
2. Cliquez sur l'icône **QR code** en haut (« Se connecter avec l'application mobile ») et choisissez un **code à 4 chiffres**.
3. Scannez le QR code avec l'**appareil photo** du téléphone (pas l'appli PRONOTE) et copiez le texte obtenu (il commence par `{"jeton":`).
4. Collez-le dans le formulaire avec le code à 4 chiffres. Le QR code est valable 10 minutes et une seule fois.

Si le compte a la **double authentification**, renseignez aussi le code de sécurité du compte.

### Plusieurs enfants

Une entrée = un enfant dans un établissement. Ajoutez l'intégration **une fois par enfant**, avec un **nouveau QR code** à chaque fois (un QR code ne sert qu'une fois).

- **Même établissement** : l'intégration propose les enfants du compte parent et masque ceux déjà suivis.
- **Établissements différents (collège + lycée…)** : chaque établissement a son propre PRONOTE. Ouvrez le PRONOTE du lycée (via l'ENT du lycée, souvent celui de la région, différent de celui du collège), générez le QR code depuis cette page, puis ajoutez l'intégration. Le QR code fonctionne quel que soit l'ENT, même quand l'ENT ne montre qu'un seul de vos enfants.

Chaque entrée s'appelle « Pronote – Prénom NOM (Établissement) » et les événements portent le nom de l'élève (`eleve`), pour distinguer les enfants dans vos automatisations.

### Connexion par identifiants

Adresse PRONOTE (`…/pronote/parent.html` ou `eleve.html`), identifiant et mot de passe, et le cas échéant l'ENT de l'établissement (tous les ENT gérés par pronotepy sont proposés : académies, régions, départements). Code de sécurité du compte si la double authentification est activée. Beaucoup d'ENT imposent aujourd'hui des protections incompatibles : préférez le QR code.

## Exemple : notification de cours annulé

```yaml
automation:
  - alias: "Pronote – cours annulé"
    triggers:
      - trigger: event
        event_type: pronote_leger_changement
    conditions:
      - condition: template
        value_template: "{{ trigger.event.data.annule }}"
    actions:
      - action: notify.mobile_app_mon_telephone
        data:
          title: "📚 Cours annulé"
          message: >
            {{ trigger.event.data.matiere }} le {{ as_datetime(trigger.event.data.debut).strftime('%d/%m à %Hh%M') }}
            ({{ trigger.event.data.statut or 'annulé' }})
```

## Limites

- Données en léger différé (3 relevés par jour, ou à la demande via le service).
- Ce que l'intégration affiche dépend de ce que l'établissement publie dans PRONOTE (menus, devoirs…).
- Si PRONOTE refuse la connexion deux relevés de suite (changement de mot de passe, appareils déconnectés, nouvelle année, panne de PRONOTE), une **reconnexion** apparaît dans Paramètres → Appareils et services : collez un nouveau QR code. En attendant, les dernières données restent affichées.

## Tests

```bash
pip install -r requirements_test.txt
pytest
```

Les tests simulent des comptes PRONOTE (parent avec un enfant au collège et un au lycée, deux enfants dans le même collège, refus de connexion, double authentification) : aucun vrai compte n'est nécessaire.

## Licence

MIT — voir [LICENSE](LICENSE).
