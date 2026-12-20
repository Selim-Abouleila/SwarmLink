import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))                                  # swarmlink_sim
sys.path.insert(0, str(ROOT.parents[1] / "data-engineering"))  # swarmlink_data (contrat d'événements)
