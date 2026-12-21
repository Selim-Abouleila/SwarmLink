# Simulation SwarmLink — essaim de TurtleBot3 Burger sous Gazebo

Deux niveaux, **le même code d'essaim** (`swarmlink_sim/core/`) :

| Niveau | Outil | Sert à |
|---|---|---|
| Mini-simulateur 2D | `python -m swarmlink_sim.harness` | régler/valider les algos en 2 s, sans ROS |
| Gazebo Harmonic + ROS 2 Jazzy | `ros2 launch swarmlink_sim swarm.launch.py` | voir les vrais Burger, alimenter le dashboard |

[09 — Gazebo sur un autre PC](../documentation/09-run-gazebo.md) · [10 — Lire le dashboard](../documentation/10-simulation-dashboard.md) · [11 — La 2D sans ROS](../documentation/11-local-simulation.md)

## Ce que fait l'essaim
- **Communication** : chaque robot diffuse une balise (position, vitesse, leader, n° de waypoint) à 4 Hz. Les robots ne
  s'écoutent jamais directement : tout passe par `radio_node` (portée 3,5 m, 5 % de pertes, 20-40 ms de latence, réglables).
- **Mouvement** : le leader suit des waypoints ; les suiveurs combinent suivi du leader, cohésion, séparation, alignement.
- **Évitement** : lidar 360° → répulsion + contournement toujours du même côté (évite les blocages face à face) + arrêt d'urgence frontal.
- **Pannes** : un robot silencieux plus de 2 s est déclaré en panne ; le plus petit ID vivant devient leader.
- **Dashboard** : télémétrie (pose dans le repère commun `gazebo-arena`, lidar) + événements `message_sent/received`,
  `fault_*`, `recovered`, `decision` conformes au contrat de `data-engineering`.

## Installations

### ROS2 Jazzy
```bash
export ROS_APT_SOURCE_VERSION=$(curl -s https://api.github.com/repos/ros-infrastructure/ros-apt-source/releases/latest | grep -F "tag_name" | awk -F\" '{print $4}')
curl -L -o /tmp/ros2-apt-source.deb "https://github.com/ros-infrastructure/ros-apt-source/releases/download/${ROS_APT_SOURCE_VERSION}/ros2-apt-source_${ROS_APT_SOURCE_VERSION}.$(. /etc/os-release && echo ${UBUNTU_CODENAME:-${VERSION_CODENAME}})_all.deb"
sudo dpkg -i /tmp/ros2-apt-source.deb
```
```bash
sudo apt update && sudo apt upgrade -y
sudo apt install -y ros-jazzy-desktop ros-dev-tools
```

### Gazebo
```bash
sudo apt install -y ros-jazzy-ros-gz
```

### TurtleBot3
```bash
sudo apt install -y ros-jazzy-turtlebot3 ros-jazzy-turtlebot3-msgs ros-jazzy-turtlebot3-gazebo
```

## Installation (WSL2 Ubuntu 24.04, ROS 2 Jazzy et Gazebo déjà installés)
```bash
source /opt/ros/jazzy/setup.bash
cd ~/SwarmLink                                   # le dépôt, avec ce dossier simulation/
mkdir -p ~/swarm_ws/src && ln -sfn ~/SwarmLink/simulation/swarmlink_sim ~/swarm_ws/src/swarmlink_sim
cd ~/swarm_ws && colcon build --symlink-install
echo "source ~/swarm_ws/install/setup.bash" >> ~/.bashrc && source ~/.bashrc
```

## 0) Tester sans ROS (30 s)
Pour créer la `.venv` dans `data-engineering`, voir le [guide 09](../documentation/09-run-gazebo.md).

```bash
cd ~/SwarmLink/data-engineering && .venv/bin/pip install numpy matplotlib pytest pyyaml
.venv/bin/python -m pytest -q ../simulation/swarmlink_sim/tests
cd ../simulation/swarmlink_sim
../../data-engineering/.venv/bin/python -m swarmlink_sim.harness --robots 5 --duration 120 --crash robot-01@40:80 --plot ~/essaim.png
```

## 1) Un seul robot visible sur le dashboard (monde TurtleBot3 officiel)
Ici, Gazebo et le dashboard tournent sur la même machine Linux.

```bash
# terminal A — collecteur, clés réservées à Gazebo
cd ~/SwarmLink/data-engineering
.venv/bin/python -m swarmlink_data keys --robots 8 --output ~/swarmlink-sim-keys.json   # une seule fois
.venv/bin/python -m swarmlink_data serve --with-simulation --gazebo-keys ~/swarmlink-sim-keys.json
# terminal B — Gazebo
export TURTLEBOT3_MODEL=burger
ros2 launch turtlebot3_gazebo turtlebot3_world.launch.py
# terminal C — agent de télémétrie
export SWARMLINK_ROBOT_TOKEN=$(python3 -c "import json,os;print(json.load(open(os.path.expanduser('~/swarmlink-sim-keys.json')))['robot-01'])")
~/SwarmLink/data-engineering/.venv/bin/python ~/SwarmLink/data-engineering/agents/ros2_agent.py \
  --robot-id robot-01 --run-id test-1 --collector http://127.0.0.1:8765/gazebo --scenario gazebo-sim \
  --odom-topic /odom --scan-topic /scan --outbox /tmp/ob-robot-01.sqlite --fresh-seconds 5
```
Ouvre http://127.0.0.1:8765, choisis **Simulation → External Gazebo** puis le run `test-1`. Pas de topic batterie en simulation, c'est normal.

## 2) L'essaim complet
Garde le collecteur du terminal A. Si tu as testé le robot seul, arrête les terminaux B et C avec **Ctrl+C**.

```bash
# terminal B — envoi vers http://127.0.0.1:8765/gazebo par défaut
ros2 launch swarmlink_sim swarm.launch.py n:=5 run_id:=essai-01
# terminal C — provoquer une panne, attendre quelques secondes puis réparer
ros2 run swarmlink_sim fault crash robot-01
ros2 run swarmlink_sim fault recover robot-01
```
Options utiles : `gui:=false` (plus rapide), `n:=3`, `loss:=0.2`, `range_m:=2.0`, `swarmlink:=false` (sans envoi au dashboard).
Un seul fichier de 8 clés suffit pour `n:=2` à `n:=8`. Si le dashboard tourne sur un autre PC, ajoute `collector:=http://IP_DU_PC:8765/gazebo` et utilise les clés de simulation de ce PC.

## 3) Patrouille, regroupement, dispersion
```bash
ros2 run swarmlink_sim mode scatter            # dispersion : chacun s'éloigne des voisins qu'il entend
ros2 run swarmlink_sim mode gather             # regroupement par consensus (barycentre des voisins entendus)
ros2 run swarmlink_sim mode gather 0.9 0.0     # regroupement vers un point de rendez-vous commun
ros2 run swarmlink_sim mode patrol             # retour : leader + formation en V
```
L'ordre est numéroté et recopié dans les balises : même si un seul robot l'entend, les autres l'adoptent en moins d'une seconde.
Chaque adoption est tracée dans SwarmLink comme un événement `decision` (`mode=gather`…).

| Mode | Règle (locale) | Résultat mesuré dans le mini-simulateur (5 robots, arène 8×6 m) |
|---|---|---|
| patrol | le leader (plus petit ID vivant) suit des waypoints à 65 % de la vitesse max et **attend** les retardataires ; les suiveurs visent leur place dans un V derrière lui | 0 collision sur 8 graines × 240 s |
| scatter | répulsion de tous les voisins entendus (jusqu'à la portée radio) + murs au lidar ; s'arrête quand plus personne n'est à portée | distance moyenne au plus proche voisin : 3,2 m, 0 collision |
| gather | consensus sur le barycentre des voisins entendus + séparation 0,42 m ; si des robots manquent, le plus petit ID du groupe part les chercher | portée radio 3,5 m : 12/12 regroupés (diamètre final moyen 0,8 m) ; portée 2 m : 9/12 |

Dans ces trois modes, un robot déjà connu n'est plus traité comme un obstacle par le lidar (c'était la source des trajectoires
« aléatoires » : chaque voisin déclenchait aussi un contournement latéral). Le lidar reste prioritaire pour les murs et les robots inconnus ou en panne.

Pour comparer sans ROS :
```bash
../../data-engineering/.venv/bin/python -m swarmlink_sim.harness --layout scattered --duration 240 --mode 5:scatter --mode 100:gather --plot ~/modes.png
```

## Dashboard (modifications)
- Carte « Fleet position » : bouton **LiDAR: all robots** qui superpose les mesures de tous les robots dans le repère commun.
  Le panneau lidar du bas reste celui du robot sélectionné (clique sur un autre robot pour changer).
- Le bouton **Rotate 180°** est réservé aux robots physiques dans **Real Life**.

## Localisation : vérité terrain (défaut) ou odométrie des roues
Par défaut (`localization:=ground_truth`) l'essaim **et** le dashboard utilisent la vraie pose du robot, publiée par Gazebo
(plugin `OdometryPublisher`, repère monde). C'est l'équivalent d'une localisation parfaite (type capture de mouvement).
Avec `localization:=odom`, ils utilisent l'odométrie des roues, comme un vrai TurtleBot : elle démarre à (0,0) au point d'apparition
et **dérive** dès que le robot patine, tourne sur place ou frotte un mur. Un essaim qui se localise ainsi croit être ailleurs :
c'est ce qui faisait « rejoindre des camarades derrière les murs ». Pour mesurer la dérive :
```bash
ros2 topic echo /robot_03/ground_truth --once --field pose.pose.position   # réalité
ros2 topic echo /robot_03/odom --once --field pose.pose.position           # odométrie (+ position de départ pour comparer)
```

## Vérifier que le dashboard dit vrai (position réelle vs affichée)
```bash
gz topic -e -t /world/swarm_arena/pose/info -n 1 | grep -A8 'name: "robot_03"' | head -12
```
Compare `position {x, y}` avec la position affichée pour Robot 03 (au même instant, à quelques cm près).

## Vérifications si quelque chose ne marche pas
```bash
ros2 topic list | grep robot_01                 # scan, odom, cmd_vel, radio_tx, radio_rx
ros2 topic hz /robot_01/scan                    # ≈ 5 Hz
ros2 topic echo /robot_01/odom --once           # position ≈ (0,0) au départ : hypothèse du code (voir ci-dessous)
ros2 topic echo /robot_01/cmd_vel               # des commandes doivent défiler
ros2 node list | grep -E "swarm|radio"
```

## Limites connues
- **Non testé dans Gazebo** lors de l'écriture (pas de ROS dans l'environnement de développement) : logique d'essaim, SDF,
  bridge, événements et collecteur sont testés ; les nœuds ROS et le lancement sont à valider chez toi (checklist ci-dessus).
- Avec `localization:=odom`, l'odométrie des roues dérive (voir plus haut) ; le mode par défaut utilise la pose réelle de Gazebo.
- Le leader = plus petit ID vivant **vu localement**. Avec une radio à portée limitée, deux sous-groupes peuvent avoir deux
  leaders (cas visible dans le mini-simulateur). Ce n'est pas un consensus : c'est l'objet d'une amélioration future.
- Les latences mesurées dans SwarmLink sont en temps réel ; si Gazebo tourne sous 1× en temps réel, elles sont gonflées.
- La portée radio utilise la position déclarée dans la balise (odométrie parfaite), pas la vérité terrain.
