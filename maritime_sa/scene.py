"""The Scene: everything the pipeline needs for one evaluation instant.

This is the in-memory equivalent of the Postgres/PostGIS + Redis state in the
architecture diagram (build plan Section 5). The scenario generator builds
one; the live ingest workers would keep one hydrated.
"""

from __future__ import annotations

from dataclasses import dataclass, field

from .contacts import Contact, ProtectedAsset
from .environment import EnvironmentField
from .eo import Camera
from .geofence import GeofenceSet
from .interference import InterferenceField
from .manifest import Manifest
from .tracks import Track


@dataclass(slots=True)
class Scene:
    now: float
    aoi_name: str = "Black Sea"
    tracks: dict[int, Track] = field(default_factory=dict)
    contacts: list[Contact] = field(default_factory=list)
    manifest: Manifest = field(default_factory=Manifest)
    geofences: GeofenceSet = field(default_factory=GeofenceSet)
    interference: InterferenceField = field(default_factory=InterferenceField)
    environment: EnvironmentField = field(default_factory=EnvironmentField)
    cameras: dict[str, Camera] = field(default_factory=dict)
    protected_assets: list[ProtectedAsset] = field(default_factory=list)
    ports: dict[str, tuple[float, float]] = field(default_factory=dict)           # name -> (lat, lon)
    occupied_ports: dict[str, tuple[float, float]] = field(default_factory=dict)  # name -> (lat, lon)
    cleared_contacts: set[str] = field(default_factory=set)   # restraint term input
    covered_contacts: set[str] = field(default_factory=set)

    def contact(self, contact_id: str) -> Contact | None:
        return next((c for c in self.contacts if c.contact_id == contact_id), None)
