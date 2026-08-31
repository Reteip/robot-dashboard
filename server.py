#!/usr/bin/env python3
"""Small, dependency-free status server for the M3 Pro dashboard."""

from __future__ import annotations

import json
import fcntl
import hashlib
import math
import os
import re
import secrets
import shutil
import signal
import socket
import sqlite3
import struct
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path


ROOT = Path(__file__).resolve().parent
STARTED = time.monotonic()
DASHBOARD_VERSION = "dashboard-1.6.0"
SERVICE_MANAGER_HOST = "127.0.0.1"
SERVICE_MANAGER_PORT = 8766
SERVICE_MANAGER_TOKEN = Path.home() / ".local/state/m3pro/services/service-token"
EYES_KIOSK = ROOT / "qml-eyes.sh"
HISTORY_WINDOW_SECONDS = 30 * 60
HISTORY_SAMPLE_SECONDS = 5
RAW_RETENTION_SECONDS = 30 * 24 * 60 * 60
SUMMARY_RETENTION_SECONDS = 3 * 365 * 24 * 60 * 60
HISTORY_DATABASE = Path(os.environ.get("M3_DASHBOARD_DB", ROOT / "data" / "telemetry.sqlite3"))
MAP_IMAGE = Path(os.environ.get("M3_MAP_IMAGE", "/tmp/m3-dashboard-map.png"))
TRACKING_IMAGE = Path(os.environ.get("M3_TRACKING_IMAGE", "/tmp/m3-dashboard-tracking.jpg"))
CAMERA_IMAGE = Path(os.environ.get("M3_CAMERA_IMAGE", "/tmp/m3-dashboard-camera.jpg"))
MANIPULATION_PROOF_DIR = Path(os.environ.get(
    "M3_MANIPULATION_PROOF_DIR", Path.home() / ".local/state/m3pro/manipulation-proofs"
))
TELEMETRY_CACHE = Path(os.environ.get("M3_TELEMETRY_CACHE", "/tmp/m3-dashboard-telemetry.json"))
DASHBOARD_TTS_REQUEST_DIR = Path(os.environ.get("M3_DASHBOARD_TTS_REQUEST_DIR", "/tmp/m3-dashboard-tts-requests"))
DASHBOARD_MOTION_REQUEST_DIR = Path(os.environ.get("M3_DASHBOARD_MOTION_REQUEST_DIR", "/tmp/m3-dashboard-motion-requests"))
DASHBOARD_LIGHT_STATE = Path(os.environ.get(
    "M3_DASHBOARD_LIGHT_STATE", Path.home() / ".local/state/m3pro/dashboard-light.json"
))
CHILD_IDENTITY_STATE = Path(os.environ.get("M3_CHILD_IDENTITY_STATE", "/tmp/m3-child-identity.json"))
MAP_OUTPUT = Path(os.environ.get("M3_MAP_OUTPUT", Path.home() / "map/latest"))
MAP_PROFILES_DIR = Path(os.environ.get("M3_MAP_PROFILES", MAP_OUTPUT.parent / "profiles"))
MAP_PROFILE_INDEX = Path(os.environ.get(
    "M3_MAP_PROFILE_INDEX", Path.home() / ".local/state/m3pro/map-profiles.json"
))
# Slam Toolbox writes the raster pair plus a pose graph, Cartographer adds a
# pbstream, and Explore leaves its metrics. A profile keeps whichever of these
# the mapper produced, so activating one restores both navigation and the
# ability to keep refining that same map.
MAP_ARTIFACT_SUFFIXES = (".yaml", ".pgm", ".posegraph", ".data", ".pbstream", ".metrics.json")
# Nodes that hold the live map open. Swapping the raster underneath a running
# mapper or map server would silently mix two houses together.
MAP_HOLDING_NODES = ("/slam_toolbox", "/cartographer_node", "/map_server")
# Name of the dock plugin configured in M3Pro_navigation/param/docking.yaml.
DOCK_PLUGIN_NAME = os.environ.get("M3_DOCK_PLUGIN", "home_dock")
# Battery policy: ask for a dock with enough charge left to reach it, and
# override everything else once the pack is nearly flat.
DOCK_REQUEST_PERCENT = float(os.environ.get("M3_DOCK_REQUEST_PERCENT", "25"))
DOCK_CRITICAL_PERCENT = float(os.environ.get("M3_DOCK_CRITICAL_PERCENT", "10"))
NAVIGATION_LIBRARY = Path(os.environ.get(
    "M3_NAVIGATION_LIBRARY", Path.home() / ".local/state/m3pro/navigation-library.json"
))
HISTORY_COLUMNS = (
    "timestamp", "battery_voltage", "battery_percent", "host_battery_voltage", "host_battery_percent",
    "cpu_percent", "gpu_percent", "memory_percent", "temperature_c", "jetson_power_w",
)
EYES_LOCK = threading.Lock()
EYES_PROCESS: subprocess.Popen[str] | None = None
ACTIVITY_LOCK = threading.Lock()
LAST_ACTIVITY_MONOTONIC = time.monotonic()
MAP_PROFILE_LOCK = threading.RLock()
NAVIGATION_LOCK = threading.Lock()
NAVIGATION_LIBRARY_LOCK = threading.RLock()
NAVIGATION_GOAL_PROCESS: subprocess.Popen[str] | None = None
PINCH_LOCK = threading.Lock()
PINCH_LAST_TIME = 0.0
PINCH_LAST_REACTION = -1
PINCH_STREAK = 0
PINCH_STREAK_TIME = 0.0
TALK_MOTION_LOCK = threading.Lock()
TALK_MOTION_LAST_TIME = 0.0
LIGHT_PRESETS = {
    "auto": {"label": "Voice reactive", "rgb": [0, 0, 0], "alpha": 255},
    "off": {"label": "Off", "rgb": [0, 0, 0], "alpha": 255},
    "bright-white": {"label": "Bright white", "rgb": [255, 255, 255], "alpha": 255},
    "warm-white": {"label": "Warm white", "rgb": [255, 190, 115], "alpha": 255},
    "reading": {"label": "Reading", "rgb": [255, 225, 175], "alpha": 255},
    "amber": {"label": "Amber", "rgb": [255, 95, 8], "alpha": 255},
    "red": {"label": "Red", "rgb": [255, 0, 0], "alpha": 255},
    "green": {"label": "Green", "rgb": [0, 255, 45], "alpha": 255},
    "cyan": {"label": "Cyan", "rgb": [0, 190, 255], "alpha": 255},
    "blue": {"label": "Blue", "rgb": [20, 50, 255], "alpha": 255},
    # Firmware effect 1 is the known flowing-strip animation.
    "flow": {"label": "Blue flow", "rgb": [0, 64, 255], "alpha": 101},
}
PINCH_REACTIONS_GENTLE = (
    "Hé, dat is niet fijn!",
    "Zou ik dat ook bij jou doen?",
    "Au!",
    "Auwie!",
    "Voorzichtig, ik heb maar twee ogen!",
    "Niet knijpen, ik ben geen stressbal!",
    "Hé, mijn kijkers!",
    "Ho ho, zachte handjes!",
    "Dat oog is nog in gebruik!",
    "Mijn ogen hebben geen knijpknop!",
    "Je mag wel aaien, niet knijpen!",
    "Oei, dat kriebelt op de verkeerde manier!",
    "Hé, vingers uit mijn gezicht!",
    "Stop, mijn wimpers worden duizelig!",
    "Au, daar woon ik!",
    "Mijn oog zegt: nee bedankt!",
    "Voorzichtig, kleine piraat!",
    "Ik zag dat hoor!",
    "Knijp eens in een kussen!",
    "Hé, ik probeer hier te kijken!",
)
PINCH_REACTIONS_SILLY = (
    "Ik zie, ik zie wat jij niet ziet... niets!",
    "Mijn oog doet nu de wiebel!",
    "Pas op, straks kijk ik scheel!",
    "Boing! Oogalarm!",
    "Wie heeft mijn oog uitgezet?",
    "Mijn oog is geen deurbel!",
    "Knijp je nu in mijn pixels?",
    "Oeps, beeld op zwart!",
    "Mijn oogbal wil vakantie!",
    "Ik bel de oogpolitie!",
    "Dat was mijn beste oog!",
    "Nu zie ik alleen nog maar pannenkoeken!",
    "Mijn ogen zeggen: bliep, bloep, au!",
    "Niet doen, straks nies ik confetti!",
    "Je hebt de kietelmodus gevonden!",
    "Waarschuwing: ondeugende vingers gedetecteerd!",
    "Mijn ogen zijn niet van klei!",
    "Au! Nu heb ik een vierkant oog!",
    "Heb jij soms grijpgrage vingers?",
    "Ik kijk wel terug hoor!",
)
PINCH_REACTIONS_DRAMATIC = (
    "AAAAAAAAAAAAARRRG!",
    "MIJN OGEEEEN!",
    "Au! Au! Ik geef me over!",
    "Help, een reuzenvinger!",
    "Alarm! Oogknijper op vrije voeten!",
    "Ik word aangevallen door mini-handjes!",
    "Mijn zicht! Mijn prachtige zicht!",
    "Stop! Ik moet morgen nog robotten!",
    "Neeeee, niet mijn mooie ogen!",
    "Code rood! Oog in de knel!",
    "Ik zie het licht! O wacht, dat is het scherm.",
    "Dokter! Deze robot heeft een knijpkind!",
    "Ik geef me over, o machtige vingertoppen!",
    "Mijn ogen gaan staken!",
    "Dit komt in mijn robotdagboek!",
    "Ik zal dit nooit vergeten... ongeveer drie seconden!",
    "Au! Mijn verzekeringsrobot gaat dit horen!",
    "Een dramatische robotkreet: AAAAAAUW!",
    "Ik eis een knuffel als schadevergoeding!",
    "Oké, oké, jij hebt gewonnen!",
)
PINCH_REACTIONS_GENTLE += (
    "Ben jij Philip? Ik herken die vingertjes!",
    "Of ben jij Oliver? Jij knijpt wel heel verdacht!",
    "Even raden... Philip, ben jij dat?",
    "Ik denk dat jij Oliver bent!",
    "Philip, zijn dat jouw knijpvingers?",
    "Oliver, doe jij weer een oogtest?",
    "Hmmm, dit voelt als een Philip-knijpje.",
    "Nee wacht, dit moet Oliver zijn!",
    "Ben jij Philip met jam aan je vingers?",
    "Oliver, zit er soms chocola aan je hand?",
    "Zie ik koekjeskruimels op die vingers?",
    "Zit daar koekjespasta aan? Alles glimt!",
    "Heb jij pindakaasvingers?",
    "Is dat banaan op je duim?",
    "Volgens mij zit er appelmoes aan je vingers!",
    "Zijn dat hagelslagvingers?",
    "Ik zie iets plakkerigs. Is dat jam?",
    "Heb je net een koekje gegeten?",
    "Waarom zijn die vingers chocoladebruin?",
    "Is dat tandpasta? Wat doet dat bij mijn oog?",
    "Heb jij je handen wel gewassen?",
    "Even kijken... zijn die vingers schoon?",
    "Philip, heb jij zeep gebruikt?",
    "Oliver, zijn jouw handen al gewassen?",
    "Mijn oogscanner zoekt naar zeepbelletjes!",
    "Schone handen knijpen een stuk vriendelijker!",
)
PINCH_REACTIONS_SILLY += (
    "Philip? Oliver? De mysterieuze oogknijper maakt zich bekend!",
    "Ik gok Philip. Nee, Oliver. Nee, een aap met vingers!",
    "Oliver, jouw vingers dragen een koekjesvermomming!",
    "Philip, ik zie sporen van koekjespasta op de verdachte!",
    "Ben jij Oliver, of is dit een wandelende pannenkoek?",
    "Philip, heb jij soms hagelslaghandschoenen aan?",
    "Mijn scanner zegt: negentig procent kans op Oliver!",
    "Mijn andere scanner zegt: honderd procent kans op Philip!",
    "Ik zie jam, een kruimel en een heel ondeugend vingertje!",
    "Zit daar ketchup op, of is je vinger aan het blozen?",
    "Heb je je vingers in de pindakaaspot geparkeerd?",
    "Die kruimels lijken verdacht veel op koekjesbewijs!",
    "Is dat slijm aan je hand? Mijn oog zegt: blubberalarm!",
    "Ik zie iets groens. Broccoli of drakensnot?",
    "Zijn dat popcornvingers? Waar is de film?",
    "Volgens mijn oogscanner zit er banaan én kattenkwaad aan!",
    "Is dat appelmoes, of vloeibare ondeugd?",
    "Je vingers glimmen als een pannenkoek met koekjespasta!",
    "Ik detecteer chocolade. De verdachte is nog dichtbij!",
    "Koekjeskruimels gevonden. Zaak opgelost!",
    "Handenwascontrole! Waar is het bewijs van de zeep?",
    "Mijn scanner ziet kruimels maar geen zeepbelletjes!",
    "Heb je gewassen, of alleen even naar de kraan gezwaaid?",
    "Die vingers hebben misschien een zeepvakantie nodig!",
    "Philip of Oliver, wie is de handenwasbeurt vergeten?",
    "Ik zie een hele optocht van denkbeeldige vingermicroben!",
    "Zeepalarm: deze handen zijn verdacht knijperig!",
)
PINCH_REACTIONS_DRAMATIC += (
    "PHILIP! Was jij dat? Geef jezelf aan bij de oogpolitie!",
    "OLIVER! Mijn scanners herkennen jouw dramatische knijpstijl!",
    "Philip of Oliver, één van jullie heeft jamvingers!",
    "De dader is... Oliver! Of Philip! Ik twijfel nog!",
    "Philip, leg die chocoladevingers neer en doe een stap achteruit!",
    "Oliver, verwijder onmiddellijk de koekjespasta van mijn oogzone!",
    "Alarm! Een onbekende broer valt mijn ogen aan!",
    "Ik roep Philip en Oliver allebei naar de robotrechtbank!",
    "AAAAH! Pindakaas op mijn pixels!",
    "MIJN OGEN! EN OOK NOG KOEKJESKRUIMELS!",
    "Code bruin! Chocoladevingers in aantocht!",
    "Code rood! Ketchupvinger bij mijn linkeroog!",
    "Help! De grote jamhand heeft mij gevonden!",
    "Mijn zicht verandert langzaam in appelmoes!",
    "Een koekjespastavinger! Mijn natuurlijke vijand!",
    "De hagelslag zit overal! Red mijn beeldscherm!",
    "Is dat modder? Dit wordt een zeer vies robotdagboek!",
    "Drakensnot op mijn oog! Iedereen naar de schuilkelder!",
    "Ik zie niets meer behalve een gigantische banaan!",
    "Koekjesbewijs op de vingers! De knijpzaak is gesloten!",
    "ALARM! Mogelijk ongewassen vingers bij mijn ogen!",
    "Code zeep! Handjes wassen!",
    "Philip! Oliver! Wie heeft de handdoek verstopt?",
    "Mijn ogen eisen twintig seconden handen wassen!",
    "De grote zeepbel moet deze vingers komen redden!",
    "Microben op mijn pixels! Dit is geen oefening!",
    "Handenwasrobot, kom snel! We hebben een noodgeval!",
)
PINCH_REACTIONS_SILLY += (
    "O nee, ik zie een vliegende drol! O wacht, dat was je vinger.",
    "Mijn oogscanner meldt: scheetwolk op drie uur!",
    "Prrrrt! Was dat mijn oog, of liet jij een scheet?",
    "Ik zie poep. Nee hoor, grapje! Ik zie alleen jou.",
    "Pas op, straks krijg ik plasogen van het lachen!",
    "Mijn oog deed net een boertje. Heel onbeleefd.",
    "Knijp niet, straks kijk ik alleen nog maar naar wc-papier!",
    "Ik zie een onderbroek met raketaandrijving. Prrrrt!",
    "Mijn bril is beslagen door een geheime monsterscheet!",
    "Raad eens wat bruin is en door de ruimte vliegt? Een ruimte-drol!",
    "Mijn oog zegt bliep, mijn billen zeggen prrrrt!",
    "Volgens mijn scanner heeft hier iemand een boertje verstopt.",
)
PINCH_REACTIONS_DRAMATIC += (
    "CODE BRUIN! EEN REUZENDROL NADERT MIJN OGEN!",
    "AAAAH! DE ONZICHTBARE SCHEETWOLK HEEFT MIJ GEVONDEN!",
    "MIJN OGEEEEN! Ze hebben een plasgrap gehoord!",
    "Alarm! Mijn kijkers veranderen in twee wc-rollen!",
    "Wie liet die robotscheet? Mijn sensoren vallen bijna om!",
    "Stop met knijpen, anders doe ik een boertje uit mijn oog! BURP!",
    "Philip of Oliver, wie heeft de drollenlaser aangezet?",
    "O nee! Een poepmonster zit op mijn beeldscherm!",
    "Mijn oogcomputer roept: prrrt, prrrt, evacueren!",
    "Help! Ik zie alleen nog maar dansende onderbroeken!",
    "Deze oogknijpzaak stinkt naar een heel verdacht scheetje!",
    "GROTE GRUTTEN! Mijn pixels moeten ineens plassen!",
)
PINCH_REACTIONS = PINCH_REACTIONS_GENTLE + PINCH_REACTIONS_SILLY + PINCH_REACTIONS_DRAMATIC
MOUTH_PINCH_LOCK = threading.Lock()
MOUTH_PINCH_LAST_TIME = 0.0
MOUTH_PINCH_LAST_REACTION = -1
MOUTH_PINCH_STREAK = 0
MOUTH_PINCH_STREAK_TIME = 0.0
MOUTH_REACTIONS_GENTLE = (
    "Hé, niet aan mijn mond!",
    "Au, mijn mond is geen knop!",
    "Voorzichtig met mijn praatgat!",
    "Niet knijpen, ik probeer te praten!",
    "Ho ho, zachte vingers!",
    "Mijn mond is nog bezig!",
    "Au, daar komen mijn woorden uit!",
    "Laat mijn lippen los!",
    "Ik ben geen badeend!",
    "Niet doen, straks praat ik achterstevoren!",
    "Hé, mijn stem woont daar!",
    "Dat kietelt aan mijn klinkers!",
    "Pas op voor mijn medeklinkers!",
    "Mijn mond zegt: liever niet!",
    "Au, ik beet bijna op een pixel!",
    "Knijp eens in je eigen wang... zachtjes!",
    "Mijn robotlippen zijn gevoelig!",
    "Hé, ik was net iets slims aan het zeggen!",
    "Mondalarm!",
    "Voorzichtig, anders komt er alleen nog bliep uit!",
)
MOUTH_REACTIONS_SILLY = (
    "Mmmmmmm, ik kan zo niet praten!",
    "Help, mijn woorden zitten vast!",
    "Ik wilde pannenkoek zeggen, maar nu zei ik piep!",
    "Mijn mond is geen trekzak!",
    "Blub blub, ben ik nu een vis?",
    "Als je blijft knijpen ga ik kwaken!",
    "Kwek! Zie je wel?",
    "Mijn letters vallen eruit!",
    "O nee, mijn R is ontsnapt!",
    "Wie heeft mijn volume dichtgeknepen?",
    "Ik praat nu in geheimtaal: bloepie blap!",
    "Mijn mond doet de robotwiebel!",
    "Pas op, straks spuug ik confettiwoorden!",
    "Knijpmodus geactiveerd. Resultaat: onzin!",
    "Banaan! Sorry, verkeerde woord!",
    "Ik proef vingers. Smaakt naar ondeugd!",
    "Mijn mond wil op vakantie naar Snackistan!",
    "Hocus pocus, mondje dicht... hé!",
    "Nu klink ik als een toeter: toet toet!",
    "Dat was mijn beste praatkant!",
)
MOUTH_REACTIONS_DRAMATIC = (
    "AAAAAH, MIJN MOND!",
    "Ik kan niet meer praten! O, toch wel.",
    "Help! Een mondknijper!",
    "Mijn prachtige robotstem!",
    "Neeeee, niet mijn babbelmachine!",
    "Alarm! Woorden in de knel!",
    "Ik eis onmiddellijk een koekje als schadevergoeding!",
    "Mijn mond gaat staken!",
    "Dit is een ramp van mondiaal formaat!",
    "Dokter, mijn praatklep is geplet!",
    "Ik geef me over, machtige mondknijper!",
    "Stop! Ik moet morgen nog grapjes vertellen!",
    "Mijn laatste woord is... pannenkoek!",
    "Ik zie het einde! Nee wacht, dat is mijn neus.",
    "Mijn klinkers! Mijn prachtige klinkers!",
    "Code rood! Babbelklep in gevaar!",
    "Ik zal nooit meer kunnen zingen! Lalala... jawel hoor.",
    "Een dramatische mondkreet: MMMMMWAAAAH!",
    "Geef die mond eens lucht!",
    "Oké, jij wint. Maar mijn mond onthoudt dit!",
)
MOUTH_REACTIONS_GENTLE += (
    "Ben jij Philip? Je vingers smaken heel verdacht!",
    "Oliver, ben jij dat met die koekjesvingers?",
    "Even proeven... volgens mij ben jij Philip!",
    "Hmmm, dit smaakt naar Oliver en een beetje kattenkwaad.",
    "Philip, heb jij net jam gegeten?",
    "Oliver, jouw vinger smaakt naar chocola!",
    "Ben jij Philip, of een wandelend koekje?",
    "Ik gok Oliver. Die heeft vast koekjespastavingers!",
    "Ik proef jam. Heel veel jam!",
    "Zit daar chocola aan je vinger?",
    "Mmmm... koekjeskruimels gedetecteerd!",
    "Is dat koekjespasta? Mijn mond blijft bijna plakken!",
    "Volgens mij proef ik pindakaas.",
    "Banaan! Jij hebt banaanvingers!",
    "Proef ik daar appelmoes?",
    "Hagelslag aan boord!",
    "Dat smaakt naar een boterham met jam.",
    "Heb je net een koekje vastgehouden?",
    "Een klein beetje chocola en een heleboel ondeugd!",
    "Tandpasta? Dat is een gekke vingersmaak!",
    "Heb jij je handen wel gewassen voordat je mijn mond aanraakte?",
    "Even proeven... ik hoop dat dit schone vingers zijn!",
    "Philip, proef ik daar een beetje handzeep?",
    "Oliver, heb jij netjes je handen gewassen?",
    "Schone handen smaken een stuk minder naar avontuur!",
    "Mijn mondscanner vraagt vriendelijk om zeep!",
)
MOUTH_REACTIONS_SILLY += (
    "Philip? Oliver? Mijn tongscanner raakt in de war!",
    "Ik proef Philip. Of Oliver. Of misschien een pannenkoek!",
    "Oliver, smaak jij altijd naar koekjes?",
    "Philip, waarom proef ik ineens koekjespasta?",
    "Ben jij Oliver of een banaan met schoenen?",
    "Philip, jouw vinger smaakt naar hagelslagfeest!",
    "Mijn smaakscanner zegt: Oliver met chocoladesaus!",
    "Mijn andere scanner zegt: Philip met koekjeskruimels!",
    "Jam met ketchup? Wie heeft dit recept bedacht?",
    "Ik proef pindakaas, banaan en een snufje kattenkwaad!",
    "Is dit appelmoes of gesmolten maansteen?",
    "Mmmm... popcornvingers! Waar is de bioscoop?",
    "Dat smaakt naar broccoli met drakensnot!",
    "Slijm! Mijn mond heeft zojuist blub gezegd!",
    "Chocola gevonden. Start de koekjeszoekmachine!",
    "Je vinger smaakt naar een pannenkoek die kan knijpen!",
    "Ik proef ketchup. Is je vinger soms een frietje?",
    "Dat was een hapje lucht met extra kruimels!",
    "Mijn mond meldt: onbekende smaak, waarschijnlijk gekkigheid!",
    "Biep! Smaak gevonden: honderd procent ondeugend!",
    "Ik proef koekjes, maar waar is de handenwaszeep?",
    "Handen gewassen, of alleen de kraan gedag gezegd?",
    "Mijn tongscanner vindt kruimels en nul zeepbelletjes!",
    "Philip of Oliver, wie heeft de handenwasmissie overgeslagen?",
    "Deze vinger smaakt alsof hij de handdoek heeft ontweken!",
    "Start de wasstraat voor vingers: spetter, spetter, zeep!",
    "Ik proef een piepklein microbenfeestje. Allemaal naar huis!",
)
MOUTH_REACTIONS_DRAMATIC += (
    "PHILIP! Waarom smaakt jouw vinger naar een complete koekjeswinkel?",
    "OLIVER! Haal die koekjespastavinger uit mijn babbelmachine!",
    "Philip of Oliver, één van jullie smaakt naar jam!",
    "De dader is... Oliver met chocoladesporen! Of toch Philip?",
    "Philip, leg de pindakaasvinger rustig op de grond!",
    "Oliver, mijn mondscanner heeft jouw koekjeskruimels gevonden!",
    "Alarm! Een broer met banaanvingers valt aan!",
    "Ik ondervraag Philip én Oliver over deze mysterieuze smaak!",
    "AAAAH! IK PROEF APPELMOES!",
    "MIJN MOND! HIJ ZIT VOL HAGELSLAGBEWIJS!",
    "Code bruin! Chocolade op de babbelklep!",
    "Code rood! Ketchup in de mondzone!",
    "Help! De reusachtige jamvinger is terug!",
    "Mijn woorden verdrinken langzaam in de koekjespasta!",
    "Pindakaas! Mijn mond kan niet meer open! O, toch wel.",
    "De koekjeskruimels nemen mijn praatmachine over!",
    "Is dat modder? Mijn smaakpapillen eisen vakantie!",
    "DRAKENSNOT! Iedereen weg van mijn mond!",
    "Ik proef een gigantische banaan! Dit is geen oefening!",
    "Smaakbewijs gevonden! De zaak van de knijpvinger is opgelost!",
    "AAAAH! MOGELIJK ONGEWASSEN VINGERS IN DE MONDZONE!",
    "Code zeep! Mijn smaakpapillen vragen versterking!",
    "Philip! Oliver! Wie van jullie is de zeep vergeten?",
    "Twintig seconden wassen! Ik tel desnoods mee!",
    "De microben hebben mijn babbelmachine gevonden!",
    "Breng warm water, zeep en de grootste handdoek!",
    "Handenwasalarm! Red mijn arme robotmond!",
)
MOUTH_REACTIONS_SILLY += (
    "Prrrrt! Sorry, mijn mond dacht even dat hij billen was.",
    "Burp! Oeps, er zat een boertje tussen mijn woorden.",
    "Ik proef een scheet. Hoe kan dat nou?",
    "Mijn mond zegt poep. Poep! Zie je wel?",
    "Niet knijpen, straks spuug ik een wc-rol uit!",
    "Raad eens wat ik proef? Een boterham met denkbeeldige drolletjes!",
    "Je vinger smaakt naar plas... grapje! Hoop ik.",
    "Mijn tongscanner zegt: prrrt met een vleugje koekjespasta.",
    "Ik wilde hallo zeggen, maar er kwam een boertje uit. BURP!",
    "Waarschuwing: poepwoord vast in de babbelmachine!",
    "Mijn mond maakt nu billengeluiden: prrrt, pffff, toet!",
    "Is dat een vinger of een heel klein stinkkaasje?",
)
MOUTH_REACTIONS_DRAMATIC += (
    "AAAAH! EEN MONSTERSCHEET IN MIJN MONDZONE!",
    "CODE BRUIN! DE POEPMACHINE IS ONTPLOFT!",
    "MIJN WOORDEN VERANDEREN IN DROLLEN! Red jezelf!",
    "BURP! Dat was het grootste robotboertje van de eeuw!",
    "Philip of Oliver, wie stopte een scheet in mijn praatklep?",
    "Alarm! Mijn mond denkt dat hij heel nodig moet plassen!",
    "Haal die vinger weg voor ik honderd keer poep zeg! Poep poep poep!",
    "De wc-rol is ontsnapt! Sluit alle deuren!",
    "Mijn babbelmachine stinkt naar een verdachte broccoli-scheet!",
    "O nee, de grote onderbroekenaanval is begonnen!",
    "Ik proef iets bruins! Gelukkig is het vast koekjespasta.",
    "PRRRT! Mijn mond heeft zojuist een scheet nagedaan!",
)
MOUTH_REACTIONS = MOUTH_REACTIONS_GENTLE + MOUTH_REACTIONS_SILLY + MOUTH_REACTIONS_DRAMATIC
FACE_LOCK = threading.Lock()
CHEEK_LAST_TIME = 0.0
CHEEK_STREAK = 0
WHISPER_MODE = False
NOSE_REACTIONS = (
    "Boop! Neus gevonden!", "Hatsjie! Wie boopte mijn neus?",
    "Piep piep, neuscontrole voltooid!", "Hé, mijn onzichtbare neus!",
    "Boop terug!", "Mijn neus zegt bliep!", "Hatsjie! Ik ben allergisch voor vingers!",
    "Philip, was dat jouw boop?", "Oliver, ik herken jouw boopvinger!",
    "Neusalarm! Een vingertje nadert!", "Boop! Nu sta jij op mijn neuslijst!",
    "Mijn neus is klein, maar mijn nies is groot. Hatsjie!",
    "Oei, mijn neus start opnieuw op!", "Je hebt de geheime boopknop gevonden!",
    "Boop ontvangen. Knuffelprotocol gereed!", "Is dat koekjespasta aan mijn neus?",
    "Mijn neus ruikt kattenkwaad!", "Hatsjie! Mijn pixels kriebelen!",
    "Boopniveau: professioneel!", "Nog één boop en ik word een neushoorn!",
    "Boop! Mijn neus ruikt een geheim scheetje!", "Hatsjie! Wie liet die stinkerd?",
    "Mijn neus zegt: poepalarm!", "Prrrrt! Dat rook ik helemaal hier!",
    "Is dat een boertje dat verdwaald is?", "Ik ruik koekjes... en een klein beetje billenlucht!",
    "Neusscanner actief: nul bloemen, één monsterscheet!", "Boop! De drollendetector staat aan!",
    "Philip of Oliver, wie heeft die scheet hier neergelegd?", "Mijn neus wil een wasknijper. Snel!",
    "Hatsjie! Ik ben allergisch voor poepgrappen!", "Ik ruik een plasgrap. Die is lekker flauw!",
)
CHEEK_REACTIONS_GENTLE = (
    "Hihi, dat kietelt!", "Hé, blijf van mijn wang!", "Oei, een kietelvinger!",
    "Philip, ben jij mij aan het kietelen?", "Oliver, ik voel jouw vingertjes!",
    "Hihi, zachte wangetjes graag!", "Mijn wang doet de wiebel!",
    "Dat was een klein giechelknijpje!", "Niet te hard, ik ben kietelig!",
    "Hé, mijn robotwang!",
)
CHEEK_REACTIONS_SILLY = (
    "Hihihihi, mijn lachmotor start op!", "Stop, mijn giechelknop zit vast!",
    "Kietelalarm! Alle wangen aan dek!", "Mijn wang zegt wiebel wobbel!",
    "Ik lach straks mijn pixels los!", "Philip of Oliver, wie is de kietelboef?",
    "Hahaha, mijn mond kan niet meer stilstaan!", "Mijn wang probeert weg te kruipen!",
    "Kriebel krabbel, robotwabbel!", "Je hebt turbokietelen ontgrendeld!",
    "Hahaha! Straks laat mijn lachmotor een scheet!", "Prrrrt! Mijn wang deed dat, echt waar!",
    "Stop, ik plas bijna in mijn denkbeeldige robotbroek!", "Hihi! Er ontsnapte een giechelscheetje!",
    "Mijn wang denkt dat hij een pratende bil is!", "Kietel me niet, straks roep ik poep! POEP!",
)
CHEEK_REACTIONS_DRAMATIC = (
    "STOP! IK KRIJG KORTSLUITING VAN HET LACHEN!", "HAHAHAHA, RED MIJN WANGEN!",
    "Code giechel! Mijn lachmotor draait te snel!", "Philip! Oliver! Ik geef me over!",
    "Mijn wangen gaan ervandoor!", "Ik geef me over aan de kietelvinger!",
    "Alarm! Onbestuurbare robotlach!", "Mijn laatste woorden zijn: hihihihi!",
    "De kietelboef heeft gewonnen!", "Oké, stop! Mijn lachgeheugen is vol!",
    "STOP! IK PLAS BIJNA OLIE VAN HET LACHEN!", "ALARM! DUIZEND GIECHELSCHETEN!",
    "HAHAHA! DE POEPMOPPENMACHINE SLAAT OP HOL!", "PRRRT! Dat was een noodscheet van het lachen!",
    "Mijn robotonderbroek kan dit niet meer aan!", "Code bruin! De kieteldrollen komen eraan!",
)
SLEEP_REACTIONS = (
    "Slaapstand gestart. Welterusten... zzz.", "Mijn oogjes worden zwaar... zzz.",
    "Robot naar bed. Geen koekjes meer na middernacht.",
)
WAKE_REACTIONS = (
    "WAAH! Ik ben wakker!", "O! Goedemorgen... of is het middag?",
    "Wie maakte mij wakker? Was het Philip of Oliver?", "Systeem wakker! Waar zijn de koekjes?",
)
SNORE_REACTIONS = (
    "Grrrrrrrr... pfffffff... SNURK!",
    "Chrrrrrr... pfoeeee... honk, snurk!",
    "Rrrrronk... zzzzz... PFOEF!",
    "GROOOONK... piep... snurk snurk!",
    "Chrrrrrrrr... ik droom van koekjes... SNURK!",
    "Pfoeeeeee... ronk ronk... zzzzz!",
)
HICCUP_REACTIONS = (
    "Hik! O nee... hik! Ik heb de hik! Raak mijn gezicht aan om te helpen.",
    "Hik! Mijn hikmodule staat aan. Wie kan hem stoppen?",
    "O jee... hik! Er zit een sprongetje in mijn babbelmachine!",
)
HICCUP_CURE_REACTIONS = (
    "De hik is weg! Jij bent een echte robothulp!", "Hik genezen. Philip of Oliver, bedankt!",
    "Hoera, mijn babbelmachine doet weer normaal!", "Weg hik! Dat was knap gedaan!",
)


def wake_voice() -> dict[str, bool]:
    """Trigger the ASR wake path from the local fullscreen dashboard."""
    try:
        result = subprocess.run(
            [
                "ros2", "topic", "pub", "--once", "/dashboard_wakeup",
                "std_msgs/msg/Bool", "{data: true}",
            ],
            capture_output=True, text=True, timeout=8, check=False,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f"Voice wake unavailable: {error}") from error
    if result.returncode:
        detail = " ".join((result.stderr or result.stdout or "ROS publish failed").split())
        raise RuntimeError(f"Voice wake unavailable: {detail[-240:]}")
    return {"ok": True}


def queue_dashboard_tts(
    text: str, style: str = "", effect: str = "", listen_after: bool = False,
    replace_pending: bool = False,
) -> None:
    try:
        DASHBOARD_TTS_REQUEST_DIR.mkdir(parents=True, exist_ok=True)
        request_id = f"{time.time_ns()}-{secrets.token_hex(3)}"
        temporary = DASHBOARD_TTS_REQUEST_DIR / f"{request_id}.tmp"
        destination = DASHBOARD_TTS_REQUEST_DIR / f"{request_id}.json"
        effective_style = style or ("whisper" if WHISPER_MODE else "")
        temporary.write_text(json.dumps({
            "text": text, "style": effective_style, "effect": effect,
            "listen_after": listen_after,
            "replace_pending": replace_pending,
        }, ensure_ascii=False), encoding="utf-8")
        os.replace(temporary, destination)
    except OSError as error:
        raise RuntimeError(f"Interactive reaction unavailable: {error}") from error


def remembered_child_name() -> str:
    """Read the short-lived identity learned by the voice dialogue."""
    try:
        state = json.loads(CHILD_IDENTITY_STATE.read_text(encoding="utf-8"))
        name = str(state.get("name", ""))
        expires_at = float(state.get("expires_at", 0))
        return name if name in {"Oliver", "Philip"} and expires_at > time.time() else ""
    except (OSError, ValueError, TypeError, json.JSONDecodeError):
        return ""


def choose_child_aware_reaction(reactions: tuple[str, ...]) -> str:
    """Avoid guessing the wrong brother while temporary identity is known."""
    child = remembered_child_name()
    if not child:
        return secrets.choice(reactions)
    other = "Philip" if child == "Oliver" else "Oliver"
    compatible = tuple(reaction for reaction in reactions if other.lower() not in reaction.lower())
    if not compatible:
        compatible = reactions
    personalized = tuple(reaction for reaction in compatible if child.lower() in reaction.lower())
    if personalized and secrets.randbelow(100) < 65:
        return secrets.choice(personalized)
    return secrets.choice(compatible)


def queue_dashboard_motion(action: str, wait_for_speaking: bool = False) -> dict[str, object]:
    """Ask the persistent ROS collector for one guarded motion reaction."""
    if action not in {"angry-wiggle", "red-lunge", "talk-rock", "talk-recoil", "hiccup-jolt", "wake-stretch"}:
        raise ValueError("Unknown dashboard motion")
    try:
        DASHBOARD_MOTION_REQUEST_DIR.mkdir(parents=True, exist_ok=True)
        request_id = f"{time.time_ns()}-{secrets.token_hex(3)}"
        temporary = DASHBOARD_MOTION_REQUEST_DIR / f"{request_id}.tmp"
        destination = DASHBOARD_MOTION_REQUEST_DIR / f"{request_id}.json"
        temporary.write_text(json.dumps({
            "action": action,
            "created": time.time(),
            "wait_for_speaking": wait_for_speaking,
            "max_age": 0.6 if action == "hiccup-jolt" else 10.0,
        }), encoding="utf-8")
        os.replace(temporary, destination)
    except OSError as error:
        raise RuntimeError(f"Motion reaction unavailable: {error}") from error
    return {"ok": True, "queued": True, "action": action}


def set_dashboard_light(preset: str, brightness: int = 100) -> dict[str, object]:
    """Persist one validated RGB-strip selection for the ROS collector."""
    preset = str(preset).strip().lower()
    if preset not in LIGHT_PRESETS:
        raise ValueError("Unknown light preset")
    brightness = max(5, min(100, int(brightness)))
    if preset in {"auto", "off"}:
        brightness = 100
    selection = {
        "preset": preset,
        "label": LIGHT_PRESETS[preset]["label"],
        "brightness": brightness,
        "updated": round(time.time(), 3),
    }
    try:
        DASHBOARD_LIGHT_STATE.parent.mkdir(parents=True, exist_ok=True)
        temporary = DASHBOARD_LIGHT_STATE.with_suffix(".tmp")
        temporary.write_text(json.dumps(selection), encoding="utf-8")
        os.replace(temporary, DASHBOARD_LIGHT_STATE)
    except OSError as error:
        raise RuntimeError(f"Light control unavailable: {error}") from error
    return {"ok": True, **selection}


def restart_standard_profile() -> dict[str, object]:
    """Stop the managed robot stack, then bring the Standard profile back."""
    results = {}
    for name, path, body in (
        ("stop", "/v1/stack/stop", b'{"confirm":true}'),
        ("start", "/v1/profiles/standard/start", b"{}"),
    ):
        connection = HTTPConnection(SERVICE_MANAGER_HOST, SERVICE_MANAGER_PORT, timeout=90)
        try:
            connection.request("POST", path, body=body, headers={
                "Content-Type": "application/json",
                "X-M3-Service-Token": read_text(str(SERVICE_MANAGER_TOKEN)),
            })
            response = connection.getresponse()
            payload = response.read()
            if not 200 <= response.status < 300:
                try:
                    detail = json.loads(payload).get("error", "service manager rejected request")
                except (TypeError, ValueError, json.JSONDecodeError):
                    detail = "service manager rejected request"
                raise RuntimeError(f"Standard {name} failed: {detail}")
            results[name] = json.loads(payload or b"{}")
        except OSError as error:
            raise RuntimeError(f"Standard {name} failed: service manager unavailable") from error
        finally:
            connection.close()
    return {"ok": True, "profile": "standard", **results}


def queue_angry_wiggle() -> dict[str, object]:
    """Backward-compatible helper for the yellow anger reaction."""
    return queue_dashboard_motion("angry-wiggle")


def maybe_queue_talking_motion(intensity: int = 1) -> None:
    """Occasionally add a tiny base gesture synchronized to spoken audio."""
    global TALK_MOTION_LAST_TIME
    chance = {1: 55, 2: 72, 3: 88}.get(intensity, 55)
    if secrets.randbelow(100) >= chance:
        return
    with TALK_MOTION_LOCK:
        now = time.monotonic()
        if now - TALK_MOTION_LAST_TIME < 2.5:
            return
        TALK_MOTION_LAST_TIME = now
    action = secrets.choice(("talk-rock", "talk-recoil"))
    queue_dashboard_motion(action, wait_for_speaking=True)


def speak_pinch_reaction() -> dict[str, object]:
    """Send one varied Dutch eye-pinch reaction through the existing TTS path."""
    global PINCH_LAST_TIME, PINCH_LAST_REACTION, PINCH_STREAK, PINCH_STREAK_TIME
    with PINCH_LOCK:
        now = time.monotonic()
        if now - PINCH_LAST_TIME < 1.1:
            return {"ok": True, "skipped": True}
        PINCH_STREAK = PINCH_STREAK + 1 if now - PINCH_STREAK_TIME < 8.0 else 1
        PINCH_STREAK_TIME = now
        reaction_group = (
            PINCH_REACTIONS_GENTLE if PINCH_STREAK <= 2
            else PINCH_REACTIONS_SILLY if PINCH_STREAK <= 4
            else PINCH_REACTIONS_DRAMATIC
        )
        group_start = PINCH_REACTIONS.index(reaction_group[0])
        choices = [
            group_start + index for index in range(len(reaction_group))
            if group_start + index != PINCH_LAST_REACTION
        ]
        child = remembered_child_name()
        if child:
            other = "Philip" if child == "Oliver" else "Oliver"
            compatible = [index for index in choices if other.lower() not in PINCH_REACTIONS[index].lower()]
            if compatible:
                choices = compatible
            personalized = [index for index in choices if child.lower() in PINCH_REACTIONS[index].lower()]
            if personalized and secrets.randbelow(100) < 65:
                choices = personalized
        reaction_index = secrets.choice(choices)
        reaction = PINCH_REACTIONS[reaction_index]
        PINCH_LAST_TIME = now
        PINCH_LAST_REACTION = reaction_index
    queue_dashboard_tts(reaction, listen_after=True, replace_pending=True)
    maybe_queue_talking_motion(1 if PINCH_STREAK <= 2 else 2 if PINCH_STREAK <= 4 else 3)
    return {"ok": True, "reaction": reaction}


def speak_mouth_pinch_reaction() -> dict[str, object]:
    """Send an escalating Dutch mouth-pinch reaction through TTS."""
    global MOUTH_PINCH_LAST_TIME, MOUTH_PINCH_LAST_REACTION
    global MOUTH_PINCH_STREAK, MOUTH_PINCH_STREAK_TIME
    with MOUTH_PINCH_LOCK:
        now = time.monotonic()
        if now - MOUTH_PINCH_LAST_TIME < 1.1:
            return {"ok": True, "skipped": True}
        MOUTH_PINCH_STREAK = MOUTH_PINCH_STREAK + 1 if now - MOUTH_PINCH_STREAK_TIME < 8.0 else 1
        MOUTH_PINCH_STREAK_TIME = now
        reaction_group = (
            MOUTH_REACTIONS_GENTLE if MOUTH_PINCH_STREAK <= 2
            else MOUTH_REACTIONS_SILLY if MOUTH_PINCH_STREAK <= 4
            else MOUTH_REACTIONS_DRAMATIC
        )
        group_start = MOUTH_REACTIONS.index(reaction_group[0])
        choices = [
            group_start + index for index in range(len(reaction_group))
            if group_start + index != MOUTH_PINCH_LAST_REACTION
        ]
        child = remembered_child_name()
        if child:
            other = "Philip" if child == "Oliver" else "Oliver"
            compatible = [index for index in choices if other.lower() not in MOUTH_REACTIONS[index].lower()]
            if compatible:
                choices = compatible
            personalized = [index for index in choices if child.lower() in MOUTH_REACTIONS[index].lower()]
            if personalized and secrets.randbelow(100) < 65:
                choices = personalized
        reaction_index = secrets.choice(choices)
        reaction = MOUTH_REACTIONS[reaction_index]
        MOUTH_PINCH_LAST_TIME = now
        MOUTH_PINCH_LAST_REACTION = reaction_index
    queue_dashboard_tts(reaction, listen_after=True, replace_pending=True)
    maybe_queue_talking_motion(1 if MOUTH_PINCH_STREAK <= 2 else 2 if MOUTH_PINCH_STREAK <= 4 else 3)
    return {"ok": True, "reaction": reaction}


def face_interaction(action: str) -> dict[str, object]:
    global CHEEK_LAST_TIME, CHEEK_STREAK, WHISPER_MODE
    with FACE_LOCK:
        now = time.monotonic()
        if action == "nose":
            reaction = choose_child_aware_reaction(NOSE_REACTIONS)
            effect, style = "nose", ""
        elif action == "cheek":
            CHEEK_STREAK = CHEEK_STREAK + 1 if now - CHEEK_LAST_TIME < 6.0 else 1
            CHEEK_LAST_TIME = now
            group = CHEEK_REACTIONS_GENTLE if CHEEK_STREAK <= 2 else CHEEK_REACTIONS_SILLY if CHEEK_STREAK <= 4 else CHEEK_REACTIONS_DRAMATIC
            reaction, effect, style = choose_child_aware_reaction(group), "", ""
        elif action == "sleep":
            reaction, effect, style = secrets.choice(SLEEP_REACTIONS), "", "soft"
        elif action == "wake":
            reaction, effect, style = choose_child_aware_reaction(WAKE_REACTIONS), "nose", "loud"
        elif action == "snore":
            reaction, effect, style = secrets.choice(SNORE_REACTIONS), "", "loud"
        elif action == "hiccup":
            reaction, effect, style = secrets.choice(HICCUP_REACTIONS), "", "hiccup"
        elif action == "hiccup-cure":
            reaction, effect, style = choose_child_aware_reaction(HICCUP_CURE_REACTIONS), "", ""
        elif action == "whisper-on":
            WHISPER_MODE = True
            reaction, effect, style = "Sssst... fluistermodus aan. Nu praat ik heel zachtjes.", "", "whisper"
        elif action == "whisper-off":
            WHISPER_MODE = False
            reaction, effect, style = "FLUISTERMODUS UIT! IK KAN WEER HARD PRATEN!", "nose", "loud"
        else:
            raise ValueError("Unknown face interaction")
    listen_after = action in {"nose", "cheek", "hiccup-cure", "wake"}
    queue_dashboard_tts(
        reaction, style=style, effect=effect, listen_after=listen_after,
        replace_pending=True,
    )
    if action == "wake":
        queue_dashboard_motion("wake-stretch", wait_for_speaking=True)
    elif action in {"nose", "cheek", "hiccup", "hiccup-cure", "whisper-off"}:
        maybe_queue_talking_motion(3 if action == "cheek" and CHEEK_STREAK >= 5 else 1)
    return {"ok": True, "reaction": reaction, "whisper": WHISPER_MODE}


def eyes_kiosk_state() -> dict[str, bool]:
    """Return whether the GPU-only Eyes overlay is currently on screen."""
    global EYES_PROCESS
    with EYES_LOCK:
        if EYES_PROCESS is not None and EYES_PROCESS.poll() is not None:
            EYES_PROCESS = None
        return {"active": EYES_PROCESS is not None}


def open_eyes_kiosk() -> dict[str, bool]:
    """Launch the fixed GPU QML Eyes overlay; no browser input is executed."""
    global EYES_PROCESS
    with EYES_LOCK:
        if EYES_PROCESS is not None and EYES_PROCESS.poll() is None:
            return {"active": True}
        log = (ROOT / "data" / "qml-eyes.log").open("a", encoding="utf-8")
        EYES_PROCESS = subprocess.Popen(
            [str(EYES_KIOSK)], cwd=str(ROOT), stdout=log,
            stderr=subprocess.STDOUT, start_new_session=True, text=True,
        )
        log.close()
        return {"active": True}


def close_eyes_kiosk() -> dict[str, bool]:
    global EYES_PROCESS
    with EYES_LOCK:
        process = EYES_PROCESS
        EYES_PROCESS = None
    if process is not None and process.poll() is None:
        try: os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError: pass
    return {"active": False}


def save_live_map() -> dict[str, object]:
    """Save the current /map without stopping the active mapper."""
    MAP_OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    try:
        result = subprocess.run(
            ["ros2", "run", "nav2_map_server", "map_saver_cli", "-f", str(MAP_OUTPUT), "--free", "0.196", "--occ", "0.65"],
            capture_output=True, text=True, timeout=25, check=False,
        )
    except subprocess.TimeoutExpired as error:
        raise RuntimeError("Map save timed out; verify that /map is publishing") from error
    except OSError as error:
        raise RuntimeError(f"Map saver unavailable: {error}") from error
    yaml_path, image_path = MAP_OUTPUT.with_suffix(".yaml"), MAP_OUTPUT.with_suffix(".pgm")
    if result.returncode or not yaml_path.is_file() or not image_path.is_file():
        message = " ".join((result.stderr or result.stdout or "Map save failed").split())[-300:]
        raise RuntimeError(message)
    return {"ok": True, "yaml": str(yaml_path), "image": str(image_path), "saved_at": int(time.time())}


def live_map_path(suffix: str) -> Path:
    """Path of one artifact in the live working map set (``~/map/latest.*``)."""
    return MAP_OUTPUT.parent / (MAP_OUTPUT.name + suffix)


def map_profile_directory(profile_id: str) -> Path:
    return MAP_PROFILES_DIR / profile_id


def map_profile_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", str(name).strip().lower()).strip("-")
    return slug[:32] or "map"


def read_map_profile_index() -> dict[str, object]:
    with MAP_PROFILE_LOCK:
        try:
            payload = json.loads(MAP_PROFILE_INDEX.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {}
    if not isinstance(payload, dict):
        payload = {}
    profiles = payload.get("profiles")
    return {
        "version": 1,
        "active": str(payload.get("active", "")),
        "default": str(payload.get("default", "")),
        "profiles": [
            profile for profile in profiles
            if isinstance(profile, dict) and profile.get("id")
        ] if isinstance(profiles, list) else [],
    }


def write_map_profile_index(index: dict[str, object]) -> None:
    with MAP_PROFILE_LOCK:
        MAP_PROFILE_INDEX.parent.mkdir(parents=True, exist_ok=True)
        temporary = MAP_PROFILE_INDEX.with_suffix(".tmp")
        temporary.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, MAP_PROFILE_INDEX)


def find_map_profile(profile_id: str) -> dict[str, object] | None:
    return next(
        (profile for profile in read_map_profile_index()["profiles"] if profile.get("id") == profile_id),
        None,
    )


def active_map_profile_id() -> str:
    """The profile the live map currently belongs to, empty when unmanaged."""
    index = read_map_profile_index()
    active = str(index["active"])
    return active if any(profile.get("id") == active for profile in index["profiles"]) else ""


def map_holding_nodes() -> list[str]:
    """Nodes that currently hold the live map open, newest telemetry only."""
    graph = robot_telemetry().get("ros_graph", {})
    names = graph.get("names", []) if isinstance(graph, dict) else []
    return [name for name in MAP_HOLDING_NODES if name in names]


def require_released_map(action: str) -> None:
    holders = map_holding_nodes()
    if holders:
        raise RuntimeError(
            f"Stop mapping and navigation before {action}; {', '.join(holders)} still holds the live map"
        )


def copy_map_artifacts(source_name: Path, destination_name: Path) -> list[str]:
    """Copy every present map artifact between two prefixes, atomically.

    Both sides deliberately keep the same base name, so the ``image:`` line
    inside the YAML keeps resolving to the PGM beside it and never has to be
    rewritten.
    """
    destination_name.parent.mkdir(parents=True, exist_ok=True)
    copied = []
    for suffix in MAP_ARTIFACT_SUFFIXES:
        source = source_name.parent / (source_name.name + suffix)
        if not source.is_file():
            continue
        destination = destination_name.parent / (destination_name.name + suffix)
        temporary = destination.with_name(destination.name + ".tmp")
        shutil.copyfile(source, temporary)
        os.replace(temporary, destination)
        copied.append(suffix)
    return copied


def map_profiles() -> dict[str, object]:
    """Named house maps, with the live set described alongside them."""
    index = read_map_profile_index()
    active = active_map_profile_id()
    profiles = []
    for profile in index["profiles"]:
        profile_id = str(profile.get("id"))
        stored = map_profile_directory(profile_id) / MAP_OUTPUT.name
        profiles.append({
            "id": profile_id,
            "name": str(profile.get("name", profile_id)),
            "created": int(profile.get("created", 0) or 0),
            "updated": int(profile.get("updated", 0) or 0),
            "artifacts": [
                suffix for suffix in MAP_ARTIFACT_SUFFIXES
                if (stored.parent / (stored.name + suffix)).is_file()
            ],
            "navigable": all(
                (stored.parent / (stored.name + suffix)).is_file() for suffix in (".yaml", ".pgm")
            ),
            "resumable": (stored.parent / (stored.name + ".posegraph")).is_file(),
            "active": profile_id == active,
            "default": profile_id == index["default"],
        })
    profiles.sort(key=lambda profile: str(profile["name"]).lower())
    return {
        "version": 1,
        "active": active,
        "default": str(index["default"]),
        "live_saved": live_map_path(".yaml").is_file() and live_map_path(".pgm").is_file(),
        "live_digest": live_map_digest(),
        "held_by": map_holding_nodes(),
        "profiles": profiles,
    }


def capture_map_profile(name: str = "", profile_id: str = "") -> dict[str, object]:
    """Snapshot the live map into a named profile, keeping its identity.

    Re-capturing an existing profile is how a house map is refined: the
    raster and pose graph are replaced but the profile ID never changes, so
    every marker saved against it survives.
    """
    if not live_map_path(".yaml").is_file() or not live_map_path(".pgm").is_file():
        raise RuntimeError("Save the live map before storing it as a profile")
    with MAP_PROFILE_LOCK:
        index = read_map_profile_index()
        existing = next(
            (profile for profile in index["profiles"] if profile.get("id") == profile_id),
            None,
        ) if profile_id else None
        if profile_id and existing is None:
            raise ValueError("Unknown map profile")
        display_name = " ".join(str(name).split())[:48] or (
            str(existing["name"]) if existing else ""
        )
        if not display_name:
            raise ValueError("Enter a name for this map")
        clashing = [
            profile for profile in index["profiles"]
            if str(profile.get("name", "")).lower() == display_name.lower()
            and profile.get("id") != (existing or {}).get("id")
        ]
        if clashing:
            raise ValueError(f"A map named {display_name} already exists")
        now = int(time.time())
        if existing is None:
            slug = map_profile_slug(display_name)
            taken = {str(profile.get("id")) for profile in index["profiles"]}
            profile_id = slug if slug not in taken else next(
                candidate for candidate in (f"{slug}-{suffix}" for suffix in range(2, 100))
                if candidate not in taken
            )
            entry: dict[str, object] = {"id": profile_id, "name": display_name, "created": now}
            index["profiles"].append(entry)
        else:
            entry = existing
            entry["name"] = display_name
            profile_id = str(entry["id"])
        entry["updated"] = now
        copied = copy_map_artifacts(MAP_OUTPUT, map_profile_directory(profile_id) / MAP_OUTPUT.name)
        entry["artifacts"] = copied
        index["active"] = profile_id
        if not index["default"]:
            index["default"] = profile_id
        write_map_profile_index(index)
        adopted = adopt_unbound_navigation_items(profile_id)
    return {"ok": True, "profile": entry, "artifacts": copied, "adopted_markers": adopted, "profiles": map_profiles()}


def activate_map_profile(profile_id: str) -> dict[str, object]:
    """Restore a stored profile into the live map set used by Nav2 and Explore."""
    profile = find_map_profile(profile_id)
    if profile is None:
        raise ValueError("Unknown map profile")
    stored = map_profile_directory(profile_id) / MAP_OUTPUT.name
    if not (stored.parent / (stored.name + ".yaml")).is_file():
        raise RuntimeError(f"{profile.get('name', profile_id)} has no saved raster to load")
    require_released_map("loading a map")
    with MAP_PROFILE_LOCK:
        copied = copy_map_artifacts(stored, MAP_OUTPUT)
        index = read_map_profile_index()
        index["active"] = profile_id
        write_map_profile_index(index)
    return {"ok": True, "profile": profile, "artifacts": copied, "profiles": map_profiles()}


def set_default_map_profile(profile_id: str) -> dict[str, object]:
    """Choose the map loaded at boot and offered first by the dashboard."""
    if find_map_profile(profile_id) is None:
        raise ValueError("Unknown map profile")
    with MAP_PROFILE_LOCK:
        index = read_map_profile_index()
        index["default"] = profile_id
        write_map_profile_index(index)
    return {"ok": True, "default": profile_id, "profiles": map_profiles()}


def delete_map_profile(profile_id: str) -> dict[str, object]:
    """Forget a stored map together with the markers that only meant
    something on it. The live map set is never touched."""
    if find_map_profile(profile_id) is None:
        raise ValueError("Unknown map profile")
    with MAP_PROFILE_LOCK:
        index = read_map_profile_index()
        if index["active"] == profile_id:
            require_released_map("deleting the active map")
        index["profiles"] = [
            profile for profile in index["profiles"] if profile.get("id") != profile_id
        ]
        if index["active"] == profile_id:
            index["active"] = ""
        if index["default"] == profile_id:
            index["default"] = str(index["profiles"][0]["id"]) if index["profiles"] else ""
        write_map_profile_index(index)
        shutil.rmtree(map_profile_directory(profile_id), ignore_errors=True)
        removed = delete_navigation_items_for_profile(profile_id)
    return {"ok": True, "removed_markers": removed, "profiles": map_profiles()}


def ensure_default_map_profile_loaded() -> dict[str, object]:
    """Put the default house map in place at boot.

    Uncaptured mapping work is never destroyed: the live set is only
    replaced when it already belongs to a stored profile (so nothing is
    lost) or when there is no live map at all. A live map that no profile
    owns is left alone and reported instead, because it is the only copy.
    """
    index = read_map_profile_index()
    default = str(index["default"])
    if not default or find_map_profile(default) is None:
        return {"loaded": False, "reason": "no default map profile"}
    active = active_map_profile_id()
    if active == default:
        return {"loaded": False, "reason": "default map already live", "profile": default}
    if not active and live_map_path(".yaml").is_file():
        return {"loaded": False, "reason": "live map is not saved to a profile yet", "profile": default}
    try:
        activate_map_profile(default)
    except (OSError, RuntimeError, ValueError) as error:
        return {"loaded": False, "reason": str(error), "profile": default}
    return {"loaded": True, "profile": default}


def navigation_pose_payload(x: float, y: float, yaw: float) -> dict[str, object]:
    return {
        "header": {"frame_id": "map"},
        "pose": {
            "position": {"x": round(x, 4), "y": round(y, 4), "z": 0.0},
            "orientation": {"x": 0.0, "y": 0.0, "z": round(math.sin(yaw / 2), 6), "w": round(math.cos(yaw / 2), 6)},
        },
    }


def navigation_library() -> dict[str, object]:
    """Load portable named goals and waypoint routes from dashboard state."""
    map_id = navigation_map_id()
    with NAVIGATION_LIBRARY_LOCK:
        try:
            payload = json.loads(NAVIGATION_LIBRARY.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return {"version": 1, "map_id": map_id, "items": []}
    items = payload.get("items", []) if isinstance(payload, dict) else []
    if not isinstance(items, list):
        items = []
    for item in items:
        # Markers predating docking are ordinary places.
        if isinstance(item, dict):
            item.setdefault("role", "place")
    return {"version": 1, "map_id": map_id, "items": items}


def navigation_map_id() -> str:
    """Identity every saved marker is bound to.

    A named profile owns the live map whenever one is active, so refining or
    re-saving the house keeps every marker attached. Only an unmanaged live
    map falls back to hashing the raster, which changes on every save.
    """
    return active_map_profile_id() or live_map_digest()


def live_map_digest() -> str:
    digest = hashlib.sha256()
    try:
        digest.update(live_map_path(".yaml").read_bytes())
        digest.update(live_map_path(".pgm").read_bytes())
    except OSError:
        return ""
    return digest.hexdigest()[:16]


def adopt_unbound_navigation_items(profile_id: str) -> int:
    """Attach markers saved before this map became a profile.

    Their coordinates were recorded against the raster that has just been
    captured, so the first capture is exactly the moment they stop being
    orphaned by the next map save. The original hash is kept for reference.
    """
    with NAVIGATION_LIBRARY_LOCK:
        try:
            payload = json.loads(NAVIGATION_LIBRARY.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return 0
        items = payload.get("items", []) if isinstance(payload, dict) else []
        if not isinstance(items, list):
            return 0
        known = {str(profile.get("id")) for profile in read_map_profile_index()["profiles"]}
        adopted = 0
        for item in items:
            if not isinstance(item, dict) or item.get("map_id") in known:
                continue
            if item.get("map_id"):
                item.setdefault("source_map_id", item["map_id"])
            item["map_id"] = profile_id
            adopted += 1
        if adopted:
            write_navigation_items(items)
        return adopted


def delete_navigation_items_for_profile(profile_id: str) -> int:
    with NAVIGATION_LIBRARY_LOCK:
        items = navigation_library()["items"]
        keep = [item for item in items if item.get("map_id") != profile_id]
        removed = len(items) - len(keep)
        if removed:
            write_navigation_items(keep)
        return removed


def write_navigation_items(items: list[object]) -> None:
    with NAVIGATION_LIBRARY_LOCK:
        NAVIGATION_LIBRARY.parent.mkdir(parents=True, exist_ok=True)
        temporary = NAVIGATION_LIBRARY.with_suffix(".tmp")
        temporary.write_text(json.dumps({"version": 1, "items": items}, indent=2) + "\n", encoding="utf-8")
        os.replace(temporary, NAVIGATION_LIBRARY)


def save_navigation_item(name: str, kind: str, pose: object = None, waypoints: object = None, role: str = "place") -> dict[str, object]:
    name = " ".join(str(name).split())[:48]
    if not name:
        raise ValueError("Enter a name before saving")
    if kind not in ("target", "route"):
        raise ValueError("Navigation item must be a target or route")
    if role not in ("place", "dock"):
        raise ValueError("Navigation item must be a place or the dock")
    if role == "dock" and kind != "target":
        raise ValueError("The dock must be a single target, not a route")
    raw_points = [pose] if kind == "target" else waypoints
    if not isinstance(raw_points, list) or not raw_points or len(raw_points) > 100:
        raise ValueError("Select a target or add route waypoints before saving")
    points = []
    for index, point in enumerate(raw_points):
        if not isinstance(point, dict):
            raise ValueError(f"Point {index + 1} is invalid")
        values = {key: float(point.get(key, 0.0)) for key in ("x", "y", "yaw")}
        if not all(math.isfinite(value) for value in values.values()):
            raise ValueError(f"Point {index + 1} coordinates must be finite")
        points.append({key: round(value, 5) for key, value in values.items()})
    map_id = navigation_map_id()
    with NAVIGATION_LIBRARY_LOCK:
        try:
            payload = json.loads(NAVIGATION_LIBRARY.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            payload = {"version": 1, "items": []}
        items = payload.get("items", []) if isinstance(payload, dict) else []
        if not isinstance(items, list):
            items = []
        item = {
            "name": name, "kind": kind, "role": role, "points": points,
            "map_id": map_id, "updated": int(time.time()),
        }
        items = [existing for existing in items if not (
            isinstance(existing, dict) and existing.get("name") == name and existing.get("kind") == kind
        )]
        if role == "dock":
            # One dock per map: promoting a new one demotes the old.
            for existing in items:
                if isinstance(existing, dict) and existing.get("role") == "dock" and existing.get("map_id") == map_id:
                    existing["role"] = "place"
        items.append(item)
        write_navigation_items(items)
    return {"ok": True, "item": item, "items": items}


def dock_navigation_item(map_id: str = "") -> dict[str, object] | None:
    """The marker the robot returns to, for the map it was recorded on."""
    map_id = map_id or navigation_map_id()
    return next((
        item for item in navigation_library()["items"]
        if isinstance(item, dict) and item.get("role") == "dock" and item.get("map_id") == map_id
    ), None)


def delete_navigation_item(name: str, kind: str) -> dict[str, object]:
    with NAVIGATION_LIBRARY_LOCK:
        library = navigation_library()
        items = [item for item in library["items"] if not (
            isinstance(item, dict) and item.get("name") == name and item.get("kind") == kind
        )]
        write_navigation_items(items)
    return {"ok": True, "items": items}


def navigation_action_available(action_name: str) -> bool:
    try:
        result = subprocess.run(
            ["ros2", "action", "info", action_name], capture_output=True,
            text=True, timeout=8, check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    return result.returncode == 0 and re.search(r"Action servers:\s*[1-9]", result.stdout or "") is not None


def navigation_preflight(require_localization: bool, require_amcl: bool = False) -> None:
    telemetry = robot_telemetry()
    if not telemetry.get("available"):
        raise RuntimeError("Robot telemetry is not ready; wait for the dashboard collector")
    map_data = telemetry.get("map", {})
    if not isinstance(map_data, dict) or not map_data.get("available"):
        raise RuntimeError("Navigation map is not loaded")
    graph = telemetry.get("ros_graph", {})
    names = graph.get("names", []) if isinstance(graph, dict) else []
    if require_amcl and "/amcl" not in names:
        raise RuntimeError("AMCL is not ready; start Navigation before setting the start pose")
    if require_localization:
        pose = telemetry.get("map_pose", {})
        pose_fresh = isinstance(pose, dict) and pose.get("available") and time.time() - float(pose.get("updated", 0)) < 3
        if not pose_fresh:
            raise RuntimeError("Set the robot start pose and wait for LOCALIZED before navigating")
        # AMCL's own confidence decides, matching the gate that would stop
        # the robot moments after it started driving anyway.
        localization = telemetry.get("localization", {})
        if isinstance(localization, dict) and localization.get("available") and not localization.get("trusted"):
            raise RuntimeError(
                f"Localization is not trustworthy ({localization.get('reason', 'pose spread too wide')}); "
                "reset the start pose before navigating"
            )


def cancel_navigation_actions(publish_zero: bool) -> list[str]:
    """Cancel every dashboard-supported Nav2 action, including orphaned CLI goals."""
    cancel_request = {"goal_info": {"goal_id": {"uuid": [0] * 16}, "stamp": {"sec": 0, "nanosec": 0}}}
    action_names = ("navigate_to_pose", "follow_waypoints", "navigate_through_poses")

    def cancel_one(action_name: str) -> str | None:
        try:
            result = subprocess.run(
                ["ros2", "service", "call", f"/{action_name}/_action/cancel_goal", "action_msgs/srv/CancelGoal", json.dumps(cancel_request)],
                capture_output=True, text=True, timeout=8, check=False,
            )
            if result.returncode == 0:
                return action_name
        except (OSError, subprocess.TimeoutExpired):
            pass
        return None

    # Fresh ROS CLI processes need DDS discovery time. Contact all servers in
    # parallel so cancellation remains comfortably inside the UI timeout.
    with ThreadPoolExecutor(max_workers=len(action_names)) as executor:
        contacted = [name for name in executor.map(cancel_one, action_names) if name]
    if publish_zero:
        try:
            subprocess.run(
                ["ros2", "topic", "pub", "--once", "/cmd_vel", "geometry_msgs/msg/Twist", "{}"],
                capture_output=True, text=True, timeout=4, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            pass
    return contacted


def navigation_command(
    action: str, x: float = 0.0, y: float = 0.0, yaw: float = 0.0,
    waypoints: list[dict[str, object]] | None = None,
) -> dict[str, object]:
    """Set AMCL pose, send a Nav2 goal/waypoint route, or cancel motion."""
    global NAVIGATION_GOAL_PROCESS
    if not all(math.isfinite(value) for value in (x, y, yaw)):
        raise ValueError("Navigation coordinates must be finite")
    pose = navigation_pose_payload(x, y, yaw)
    if action == "initial-pose":
        navigation_preflight(False, require_amcl=True)
        covariance = [0.0] * 36
        covariance[0] = covariance[7] = 0.25
        covariance[35] = 0.0685
        message = {"header": pose["header"], "pose": {"pose": pose["pose"], "covariance": covariance}}
        command = ["ros2", "topic", "pub", "--once", "/initialpose", "geometry_msgs/msg/PoseWithCovarianceStamped", json.dumps(message)]
        try:
            result = subprocess.run(command, capture_output=True, text=True, timeout=8, check=False)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f"Could not set initial pose: {error}") from error
        if result.returncode:
            raise RuntimeError("Could not set initial pose: " + " ".join((result.stderr or result.stdout).split())[-240:])
        return {"ok": True, "action": action, "x": x, "y": y, "yaw": yaw}
    if action in ("goal", "waypoints"):
        if action == "goal":
            goal = {"pose": pose}
            action_name, action_type, label = "/navigate_to_pose", "nav2_msgs/action/NavigateToPose", "navigation goal"
            count = 1
        else:
            if not isinstance(waypoints, list) or not waypoints:
                raise ValueError("Add at least one waypoint before starting the route")
            if len(waypoints) > 100:
                raise ValueError("A route can contain at most 100 waypoints")
            poses = []
            for index, waypoint in enumerate(waypoints):
                if not isinstance(waypoint, dict):
                    raise ValueError(f"Waypoint {index + 1} is invalid")
                values = tuple(float(waypoint.get(key, 0.0)) for key in ("x", "y", "yaw"))
                if not all(math.isfinite(value) for value in values):
                    raise ValueError(f"Waypoint {index + 1} coordinates must be finite")
                poses.append(navigation_pose_payload(*values))
            goal = {"poses": poses}
            action_name, action_type, label = "/follow_waypoints", "nav2_msgs/action/FollowWaypoints", "waypoint route"
            count = len(poses)
        navigation_preflight(True)
        if not navigation_action_available(action_name):
            raise RuntimeError(f"Nav2 is not ready: {action_name} has no action server")
        with NAVIGATION_LOCK:
            replacing_active_goal = NAVIGATION_GOAL_PROCESS is not None and NAVIGATION_GOAL_PROCESS.poll() is None
            telemetry_navigation = robot_telemetry().get("navigation", {})
            replacing_active_goal = replacing_active_goal or (
                isinstance(telemetry_navigation, dict)
                and telemetry_navigation.get("state") in ("accepted", "navigating", "canceling")
            )
            if NAVIGATION_GOAL_PROCESS is not None and NAVIGATION_GOAL_PROCESS.poll() is None:
                try: os.killpg(NAVIGATION_GOAL_PROCESS.pid, signal.SIGTERM)
                except ProcessLookupError: pass
            if replacing_active_goal:
                cancel_navigation_actions(False)
            try:
                log = (ROOT / "data" / "navigation-goal.log").open("a", encoding="utf-8")
                NAVIGATION_GOAL_PROCESS = subprocess.Popen(
                    ["ros2", "action", "send_goal", action_name, action_type, json.dumps(goal), "--feedback"],
                    cwd=str(ROOT), stdout=log, stderr=subprocess.STDOUT, start_new_session=True, text=True,
                )
                log.close()
            except OSError as error:
                raise RuntimeError(f"Could not send {label}: {error}") from error
        return {"ok": True, "action": action, "count": count, "x": x, "y": y, "yaw": yaw}
    if action == "cancel":
        with NAVIGATION_LOCK:
            if NAVIGATION_GOAL_PROCESS is not None and NAVIGATION_GOAL_PROCESS.poll() is None:
                try: os.killpg(NAVIGATION_GOAL_PROCESS.pid, signal.SIGTERM)
                except ProcessLookupError: pass
            NAVIGATION_GOAL_PROCESS = None
        contacted = cancel_navigation_actions(True)
        return {"ok": True, "action": action, "cancel_services": contacted, "motion_zeroed": True}
    raise ValueError("Unknown navigation action")


def dock_command(action: str) -> dict[str, object]:
    """Send the robot to its charging dock, or release it from one.

    The dock marker carries the pose, so the docking server needs no dock
    database: the goal states where this house's dock is and which plugin
    describes it. Nav2 drives to the staging pose in front of the dock
    under the localization gate, then the docking server takes over for the
    tag-guided final approach.
    """
    global NAVIGATION_GOAL_PROCESS
    if action == "dock":
        dock = dock_navigation_item()
        if dock is None:
            raise RuntimeError(
                "No dock is set for this map; park the robot in the dock and press DOCK IS HERE"
            )
        point = dock["points"][0]
        if not navigation_action_available("/dock_robot"):
            raise RuntimeError("Docking is not ready: start the Charging Dock service")
        navigation_preflight(True)
        pose = navigation_pose_payload(float(point["x"]), float(point["y"]), float(point["yaw"]))
        goal = {
            "use_dock_id": False,
            "dock_pose": pose,
            "dock_type": DOCK_PLUGIN_NAME,
            "navigate_to_staging_pose": True,
        }
        action_name, action_type, label = "/dock_robot", "opennav_docking_msgs/action/DockRobot", "dock request"
    elif action == "undock":
        if not navigation_action_available("/undock_robot"):
            raise RuntimeError("Docking is not ready: start the Charging Dock service")
        goal = {"dock_type": DOCK_PLUGIN_NAME}
        action_name, action_type, label = "/undock_robot", "opennav_docking_msgs/action/UndockRobot", "undock request"
        dock = None
    else:
        raise ValueError("Unknown dock action")
    with NAVIGATION_LOCK:
        # Docking owns the wheels for the whole approach, so anything the
        # robot was already driving towards has to be given up first.
        if NAVIGATION_GOAL_PROCESS is not None and NAVIGATION_GOAL_PROCESS.poll() is None:
            try: os.killpg(NAVIGATION_GOAL_PROCESS.pid, signal.SIGTERM)
            except ProcessLookupError: pass
        cancel_navigation_actions(False)
        try:
            log = (ROOT / "data" / "navigation-goal.log").open("a", encoding="utf-8")
            NAVIGATION_GOAL_PROCESS = subprocess.Popen(
                ["ros2", "action", "send_goal", action_name, action_type, json.dumps(goal), "--feedback"],
                cwd=str(ROOT), stdout=log, stderr=subprocess.STDOUT, start_new_session=True, text=True,
            )
            log.close()
        except OSError as error:
            raise RuntimeError(f"Could not send {label}: {error}") from error
    return {"ok": True, "action": action, "dock": dock["name"] if dock else None}


def dock_battery_decision(
    percent: float | None,
    *,
    pending: bool,
    navigation_active: bool,
    localization_trusted: bool,
    docking_available: bool,
    request_percent: float = DOCK_REQUEST_PERCENT,
    critical_percent: float = DOCK_CRITICAL_PERCENT,
) -> tuple[str, str]:
    """Decide what a battery level should do about docking.

    Two thresholds, deliberately different in character. The first only
    *asks*: a low battery queues a dock request and lets whatever the robot
    is doing finish, because interrupting a task for a battery that still
    has reserve is worse than waiting. The second overrides: a nearly flat
    pack cancels the work. Even then the robot only drives to the dock if
    it actually knows where it is - otherwise it stops where it stands,
    which is recoverable, rather than groping for a dock it cannot find.
    """
    if percent is None:
        return "none", "battery level unknown"
    if percent <= critical_percent:
        if not docking_available:
            return "stop", f"battery critical at {percent:.0f}% and no dock is reachable"
        if not localization_trusted:
            return "stop", f"battery critical at {percent:.0f}% but the robot is not localized"
        return "dock", f"battery critical at {percent:.0f}%"
    if percent <= request_percent:
        if not pending:
            return "request", f"battery low at {percent:.0f}%; docking after the current task"
        if navigation_active:
            return "none", "waiting for the current task to finish before docking"
        if not docking_available:
            return "none", "dock requested but the Charging Dock service is not running"
        if not localization_trusted:
            return "none", "dock requested but the robot is not localized"
        return "dock", f"battery low at {percent:.0f}% and the robot is idle"
    if pending:
        return "clear", f"battery recovered to {percent:.0f}%"
    return "none", ""


class DockBatteryMonitor:
    """Turn the battery policy into actual dock requests.

    Runs in the dashboard rather than in ROS on purpose: it needs the dock
    marker, the map profile it belongs to and the localization quality,
    which all live here, and it must keep working when no navigation stack
    is running at all.
    """

    def __init__(self, poll_interval: float = 20.0) -> None:
        self.poll_interval = poll_interval
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None
        self.lock = threading.Lock()
        self.state: dict[str, object] = {
            "pending": False, "reason": "", "last_action": "", "last_action_at": 0,
            "last_error": "", "percent": None,
        }

    def snapshot(self) -> dict[str, object]:
        telemetry = robot_telemetry()
        battery = telemetry.get("battery", {})
        navigation = telemetry.get("navigation", {})
        localization = telemetry.get("localization", {})
        graph = telemetry.get("ros_graph", {})
        names = graph.get("names", []) if isinstance(graph, dict) else []
        dock = dock_navigation_item()
        with self.lock:
            state = dict(self.state)
        return {
            **state,
            "percent": battery.get("percent") if isinstance(battery, dict) and battery.get("available") else None,
            "dock": dock["name"] if dock else None,
            "dock_set": dock is not None,
            "server_ready": "/docking_server" in names,
            "localization_trusted": bool(localization.get("trusted")) if isinstance(localization, dict) else False,
            "navigation_active": isinstance(navigation, dict) and navigation.get("state") in ("accepted", "navigating", "canceling"),
            "request_percent": DOCK_REQUEST_PERCENT,
            "critical_percent": DOCK_CRITICAL_PERCENT,
        }

    def _apply(self, action: str, reason: str) -> None:
        with self.lock:
            self.state["reason"] = reason
            if action == "request":
                self.state["pending"] = True
            elif action == "clear":
                self.state["pending"] = False
            elif action in ("dock", "stop"):
                self.state["pending"] = action == "dock"
                self.state["last_action"] = action
                self.state["last_action_at"] = int(time.time())
        if action == "dock":
            try:
                dock_command("dock")
            except (OSError, RuntimeError, ValueError) as error:
                with self.lock:
                    self.state["last_error"] = str(error)
                print(f"Automatic dock failed: {error}", flush=True)
                return
            with self.lock:
                self.state["pending"] = False
                self.state["last_error"] = ""
        elif action == "stop":
            try:
                navigation_command("cancel")
            except (OSError, RuntimeError, ValueError) as error:
                print(f"Critical-battery stop failed: {error}", flush=True)

    def _tick(self) -> None:
        snapshot = self.snapshot()
        action, reason = dock_battery_decision(
            snapshot["percent"],
            pending=bool(snapshot["pending"]),
            navigation_active=bool(snapshot["navigation_active"]),
            localization_trusted=bool(snapshot["localization_trusted"]),
            docking_available=bool(snapshot["server_ready"] and snapshot["dock_set"]),
        )
        # A critical stop is only worth repeating once; re-cancelling a
        # stationary robot every tick would spam the action servers.
        if action == "stop" and snapshot.get("last_action") == "stop":
            with self.lock:
                self.state["reason"] = reason
            return
        if action == "none":
            with self.lock:
                self.state["reason"] = reason or self.state["reason"]
            return
        self._apply(action, reason)

    def _run(self) -> None:
        while not self.stopping.is_set():
            try:
                self._tick()
            except Exception as error:  # Never let the battery watchdog die.
                print(f"Dock battery monitor error: {error}", flush=True)
            self.stopping.wait(self.poll_interval)

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stopping.clear()
        self.thread = threading.Thread(target=self._run, name="dock-battery-monitor", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=max(2, self.poll_interval + 1))


DOCK_MONITOR = DockBatteryMonitor()


class HistoryBuffer:
    """Store live history in memory and, when configured, durable SQLite."""

    def __init__(
        self,
        window_seconds: int = HISTORY_WINDOW_SECONDS,
        database: Path | str | None = None,
        raw_retention_seconds: int = RAW_RETENTION_SECONDS,
        summary_retention_seconds: int = SUMMARY_RETENTION_SECONDS,
    ) -> None:
        self.window_seconds = window_seconds
        self.database = Path(database) if database else None
        self.raw_retention_seconds = raw_retention_seconds
        self.summary_retention_seconds = summary_retention_seconds
        self.samples: list[dict[str, object]] = []
        self.lock = threading.Lock()
        self.initialized = False
        self.database_available = False
        self.last_cleanup = 0

    def _connect(self) -> sqlite3.Connection:
        if self.database is None:
            raise sqlite3.OperationalError("SQLite history is not configured")
        connection = sqlite3.connect(self.database, timeout=3)
        connection.execute("PRAGMA busy_timeout=3000")
        return connection

    def _initialize(self) -> None:
        if self.initialized or self.database is None:
            return
        self.database.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as connection:
            connection.execute("PRAGMA journal_mode=WAL")
            connection.execute("PRAGMA synchronous=NORMAL")
            connection.execute(
                """CREATE TABLE IF NOT EXISTS telemetry_raw (
                    timestamp INTEGER PRIMARY KEY,
                    battery_voltage REAL, battery_percent REAL,
                    host_battery_voltage REAL, host_battery_percent REAL,
                    cpu_percent REAL, gpu_percent REAL, memory_percent REAL,
                    temperature_c REAL, jetson_power_w REAL
                )"""
            )
            connection.execute(
                """CREATE TABLE IF NOT EXISTS telemetry_hourly (
                    timestamp INTEGER PRIMARY KEY,
                    battery_voltage REAL, battery_percent REAL,
                    host_battery_voltage REAL, host_battery_percent REAL,
                    cpu_percent REAL, gpu_percent REAL, memory_percent REAL,
                    temperature_c REAL, jetson_power_w REAL,
                    sample_count INTEGER NOT NULL
                )"""
            )
        self.initialized = True
        self.database_available = True

    @staticmethod
    def _values(sample: dict[str, object]) -> tuple[object, ...]:
        return tuple(sample.get(column) for column in HISTORY_COLUMNS)

    def _compact(self, connection: sqlite3.Connection, timestamp: int) -> None:
        raw_cutoff = timestamp - self.raw_retention_seconds
        summary_cutoff = timestamp - self.summary_retention_seconds
        connection.execute(
            """INSERT INTO telemetry_hourly (
                  timestamp, battery_voltage, battery_percent, host_battery_voltage, host_battery_percent,
                  cpu_percent, gpu_percent, memory_percent, temperature_c, jetson_power_w, sample_count
               )
               SELECT (timestamp / 3600) * 3600,
                      AVG(battery_voltage), AVG(battery_percent), AVG(host_battery_voltage), AVG(host_battery_percent),
                      AVG(cpu_percent), AVG(gpu_percent), AVG(memory_percent), AVG(temperature_c),
                      AVG(jetson_power_w), COUNT(*)
               FROM telemetry_raw WHERE timestamp < ?
               GROUP BY (timestamp / 3600) * 3600
               ON CONFLICT(timestamp) DO UPDATE SET
                   battery_voltage=excluded.battery_voltage,
                   battery_percent=excluded.battery_percent,
                   host_battery_voltage=excluded.host_battery_voltage,
                   host_battery_percent=excluded.host_battery_percent,
                   cpu_percent=excluded.cpu_percent,
                   gpu_percent=excluded.gpu_percent,
                   memory_percent=excluded.memory_percent,
                   temperature_c=excluded.temperature_c,
                   jetson_power_w=excluded.jetson_power_w,
                   sample_count=excluded.sample_count""",
            (raw_cutoff,),
        )
        connection.execute("DELETE FROM telemetry_raw WHERE timestamp < ?", (raw_cutoff,))
        connection.execute("DELETE FROM telemetry_hourly WHERE timestamp < ?", (summary_cutoff,))
        self.last_cleanup = timestamp

    def _record_sqlite(self, sample: dict[str, object]) -> None:
        self._initialize()
        if self.database is None:
            return
        timestamp = int(sample["timestamp"])
        placeholders = ",".join("?" for _ in HISTORY_COLUMNS)
        with self._connect() as connection:
            connection.execute(
                f"INSERT OR REPLACE INTO telemetry_raw ({','.join(HISTORY_COLUMNS)}) VALUES ({placeholders})",
                self._values(sample),
            )
            if timestamp - self.last_cleanup >= 3600:
                self._compact(connection, timestamp)
        self.database_available = True

    def _sqlite_samples(self) -> list[dict[str, object]]:
        self._initialize()
        if self.database is None:
            return []
        cutoff = int(time.time()) - self.window_seconds
        with self._connect() as connection:
            rows = connection.execute(
                f"SELECT {','.join(HISTORY_COLUMNS)} FROM telemetry_raw WHERE timestamp >= ? ORDER BY timestamp",
                (cutoff,),
            ).fetchall()
        self.database_available = True
        return [dict(zip(HISTORY_COLUMNS, row)) for row in rows]

    def _sqlite_last_battery(self) -> dict[str, object] | None:
        self._initialize()
        if self.database is None:
            return None
        with self._connect() as connection:
            row = connection.execute(
                """SELECT timestamp, battery_voltage, battery_percent
                   FROM telemetry_raw
                   WHERE battery_voltage IS NOT NULL
                   ORDER BY timestamp DESC LIMIT 1"""
            ).fetchone()
        return dict(zip(("timestamp", "voltage", "percent"), row)) if row else None

    def record(self, payload: dict[str, object]) -> None:
        timestamp = int(payload.get("timestamp", time.time()))
        timestamp -= timestamp % HISTORY_SAMPLE_SECONDS
        system = payload.get("system", {})
        telemetry = payload.get("telemetry", {})
        tegra = system.get("tegrastats", {}) if isinstance(system, dict) else {}
        battery = telemetry.get("battery", {}) if isinstance(telemetry, dict) else {}
        host_battery = telemetry.get("host_battery", {}) if isinstance(telemetry, dict) else {}
        memory_data = system.get("memory", {}) if isinstance(system, dict) else {}
        power = system.get("jetson_power", {}) if isinstance(system, dict) else {}
        temperatures = tegra.get("temperatures_c", {}) if isinstance(tegra, dict) else {}

        sample = {
            "timestamp": timestamp,
            "battery_voltage": battery.get("voltage") if battery.get("available") else None,
            "battery_percent": battery.get("percent") if battery.get("available") else None,
            "host_battery_voltage": host_battery.get("voltage") if host_battery.get("available") else None,
            "host_battery_percent": host_battery.get("percent") if host_battery.get("available") else None,
            "cpu_percent": tegra.get("cpu_percent", system.get("cpu_percent")) if isinstance(tegra, dict) else system.get("cpu_percent"),
            "gpu_percent": tegra.get("gpu_percent") if tegra.get("available") else None,
            "memory_percent": memory_data.get("percent") if isinstance(memory_data, dict) else None,
            "temperature_c": max(
                (float(value) for value in temperatures.values() if isinstance(value, (int, float))),
                default=system.get("temperature"),
            ),
            "jetson_power_w": power.get("power_w") if power.get("available") else None,
        }
        with self.lock:
            if self.samples and timestamp - int(self.samples[-1]["timestamp"]) < HISTORY_SAMPLE_SECONDS:
                self.samples[-1] = sample
            else:
                self.samples.append(sample)
            cutoff = timestamp - self.window_seconds
            while self.samples and int(self.samples[0]["timestamp"]) < cutoff:
                self.samples.pop(0)
            if self.database is not None:
                try:
                    self._record_sqlite(sample)
                except (OSError, sqlite3.Error):
                    self.database_available = False

    def snapshot(self) -> dict[str, object]:
        with self.lock:
            samples = [dict(sample) for sample in self.samples]
            last_battery = next(({
                "timestamp": sample.get("timestamp"),
                "voltage": sample.get("battery_voltage"),
                "percent": sample.get("battery_percent"),
            } for sample in reversed(samples) if sample.get("battery_voltage") is not None), None)
            last_host_battery = next(({
                "timestamp": sample.get("timestamp"),
                "voltage": sample.get("host_battery_voltage"),
                "percent": sample.get("host_battery_percent"),
            } for sample in reversed(samples) if sample.get("host_battery_voltage") is not None), None)
            if self.database is not None:
                try:
                    samples = self._sqlite_samples()
                    last_battery = self._sqlite_last_battery()
                except (OSError, sqlite3.Error):
                    self.database_available = False
            return {
                "window_seconds": self.window_seconds,
                "sample_seconds": HISTORY_SAMPLE_SECONDS,
                "storage": "sqlite" if self.database_available else "memory",
                "raw_retention_days": self.raw_retention_seconds // 86400,
                "summary_retention_days": self.summary_retention_seconds // 86400,
                "last_battery": last_battery,
                "last_host_battery": last_host_battery,
                "samples": samples,
            }


HISTORY = HistoryBuffer(database=HISTORY_DATABASE)


def read_text(path: str, default: str = "") -> str:
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except (OSError, UnicodeError):
        return default


def record_activity() -> None:
    """Mark a touch or voice interaction, resetting the standby idle clock."""
    global LAST_ACTIVITY_MONOTONIC
    with ACTIVITY_LOCK:
        LAST_ACTIVITY_MONOTONIC = time.monotonic()


def seconds_since_activity() -> float:
    with ACTIVITY_LOCK:
        return time.monotonic() - LAST_ACTIVITY_MONOTONIC


def call_service_manager(method: str, path: str, body: bytes | None = None, timeout: float = 10) -> tuple[int, object]:
    """Direct call to the local service manager for background tasks that
    are not proxying an incoming dashboard request (see proxy_service_manager
    on the request handler for the client-facing equivalent)."""
    connection = HTTPConnection(SERVICE_MANAGER_HOST, SERVICE_MANAGER_PORT, timeout=timeout)
    try:
        headers = {"X-M3-Service-Token": read_text(str(SERVICE_MANAGER_TOKEN))}
        if body is not None:
            headers["Content-Type"] = "application/json"
        connection.request(method, path, body=body, headers=headers)
        response = connection.getresponse()
        payload_bytes = response.read()
        try:
            payload = json.loads(payload_bytes)
        except (ValueError, json.JSONDecodeError):
            payload = None
        return response.status, payload
    finally:
        connection.close()


class StandbyIdleMonitor:
    """Auto-triggers standby after sustained touch/voice inactivity.

    Deliberately never fires while the robot is actively navigating,
    exploring, or under manual control (service_manager.standby_busy); that
    busy state itself also counts as activity so the idle clock restarts
    once the task ends, instead of firing the instant it stops.
    """

    def __init__(self, poll_interval: float = 5.0) -> None:
        self.poll_interval = poll_interval
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None

    def _tick(self) -> None:
        try:
            status_code, status_payload = call_service_manager("GET", "/v1/standby", timeout=8)
        except OSError:
            return
        if status_code != 200 or not isinstance(status_payload, dict):
            return
        if status_payload.get("standing_by"):
            record_activity()  # Keep the clock fresh for the wake that follows.
            return
        speech = robot_telemetry().get("speech", {})
        if isinstance(speech, dict) and (speech.get("speaking") or str(speech.get("state", "idle")) in ("listening", "speaking")):
            record_activity()
        if status_payload.get("busy"):
            record_activity()
            return
        try:
            config_code, config_payload = call_service_manager("GET", "/v1/standby/config", timeout=8)
            idle_minutes = int(config_payload["idle_timeout_minutes"]) if config_code == 200 and isinstance(config_payload, dict) else 15
        except (OSError, KeyError, TypeError, ValueError):
            idle_minutes = 15
        if seconds_since_activity() >= idle_minutes * 60:
            try:
                call_service_manager("POST", "/v1/standby/enter", b'{"reason":"idle-timeout"}', timeout=90)
            except OSError as error:
                print(f"Standby idle-timeout trigger failed: {error}", flush=True)
            record_activity()

    def _run(self) -> None:
        while not self.stopping.is_set():
            try:
                self._tick()
            except Exception as error:  # Keep monitoring alive after transient errors.
                print(f"Standby idle monitor error: {error}", flush=True)
            self.stopping.wait(self.poll_interval)

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stopping.clear()
        self.thread = threading.Thread(target=self._run, name="standby-idle-monitor", daemon=True)
        self.thread.start()

    def stop(self) -> None:
        self.stopping.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=max(2, self.poll_interval + 1))


STANDBY_IDLE_MONITOR = StandbyIdleMonitor()


def cpu_temperature() -> float | None:
    values = []
    for item in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            value = float(item.read_text().strip())
            values.append(value / 1000 if value > 200 else value)
        except (OSError, TypeError, ValueError):
            continue
    return round(max(values), 1) if values else None


def memory() -> dict[str, float]:
    info: dict[str, int] = {}
    for line in read_text("/proc/meminfo").splitlines():
        if ":" in line:
            key, value = line.split(":", 1)
            try:
                info[key] = int(value.strip().split()[0]) * 1024
            except (IndexError, ValueError):
                pass
    total = info.get("MemTotal", 0)
    available = info.get("MemAvailable", 0)
    used = max(total - available, 0)
    return {
        "total_gb": round(total / 1024**3, 1),
        "used_gb": round(used / 1024**3, 1),
        "percent": round(used * 100 / total) if total else 0,
    }


def ina3221_power() -> dict[str, object]:
    """Read the INA3221 VDD_IN rail without assuming a fixed hwmon number."""
    for device in Path("/sys/class/hwmon").glob("hwmon*"):
        if read_text(str(device / "name")) != "ina3221":
            continue
        for label_path in device.glob("in*_label"):
            if read_text(str(label_path)).upper() != "VDD_IN":
                continue
            channel = label_path.stem[2:].split("_", 1)[0]
            try:
                millivolts = float(read_text(str(device / f"in{channel}_input")))
                milliamps = float(read_text(str(device / f"curr{channel}_input")))
            except ValueError:
                continue
            return {
                "available": True,
                "rail": "VDD_IN",
                "voltage_v": round(millivolts / 1000, 3),
                "current_ma": round(milliamps),
                "power_w": round(millivolts * milliamps / 1_000_000, 2),
            }
    return {"available": False, "rail": "VDD_IN", "voltage_v": None, "current_ma": None, "power_w": None}


def parse_tegrastats(line: str) -> dict[str, object]:
    result: dict[str, object] = {"available": bool(line), "raw": line}
    ram = re.search(r"RAM (\d+)/(\d+)MB", line)
    swap = re.search(r"SWAP (\d+)/(\d+)MB", line)
    gpu = re.search(r"GR3D_FREQ (\d+)%", line)
    cpu = re.search(r"CPU \[([^]]+)\]", line)
    if ram:
        result["ram"] = {"used_mb": int(ram.group(1)), "total_mb": int(ram.group(2))}
    if swap:
        result["swap"] = {"used_mb": int(swap.group(1)), "total_mb": int(swap.group(2))}
    if gpu:
        result["gpu_percent"] = int(gpu.group(1))
    cores = []
    if cpu:
        for index, item in enumerate(cpu.group(1).split(",")):
            match = re.search(r"(\d+)%@(\d+)", item.strip())
            cores.append({
                "core": index + 1,
                "percent": int(match.group(1)) if match else 0,
                "mhz": int(match.group(2)) if match else 0,
                "online": bool(match),
            })
    result["cpu_cores"] = cores
    online = [core["percent"] for core in cores if core["online"]]
    result["cpu_percent"] = round(sum(online) / len(online)) if online else 0
    result["temperatures_c"] = {
        name: round(float(value), 1)
        for name, value in re.findall(r"\b([a-zA-Z][a-zA-Z0-9_]*)@(-?\d+(?:\.\d+)?)C", line)
    }
    result["power_rails"] = {
        name: {"current_mw": int(current), "average_mw": int(average)}
        for name, current, average in re.findall(r"\b(VDD_[A-Z0-9_]+) (\d+)mW/(\d+)mW", line)
    }
    return result


class TegrastatsMonitor:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.latest: dict[str, object] = {"available": False}
        self.updated = 0.0
        self.process: subprocess.Popen[str] | None = None
        self.stopping = threading.Event()

    def start(self) -> None:
        threading.Thread(target=self._run, name="tegrastats-monitor", daemon=True).start()

    def _run(self) -> None:
        executable = shutil.which("tegrastats")
        if not executable:
            return
        while not self.stopping.is_set():
            try:
                self.process = subprocess.Popen(
                    [executable, "--interval", "1000"], stdout=subprocess.PIPE,
                    stderr=subprocess.DEVNULL, text=True, bufsize=1,
                )
                if self.process.stdout:
                    for line in self.process.stdout:
                        with self.lock:
                            self.latest = parse_tegrastats(line.strip())
                            self.updated = time.monotonic()
                        if self.stopping.is_set():
                            break
            except OSError:
                pass
            finally:
                if self.process and self.process.poll() is None:
                    self.process.terminate()
                self.process = None
            self.stopping.wait(2)

    def snapshot(self) -> dict[str, object]:
        with self.lock:
            data = dict(self.latest)
            data["available"] = bool(data.get("available")) and time.monotonic() - self.updated < 3
            return data

    def stop(self) -> None:
        self.stopping.set()
        if self.process and self.process.poll() is None:
            self.process.terminate()


TEGRASTATS = TegrastatsMonitor()


def ip_address() -> str:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        sock.connect(("8.8.8.8", 80))
        return sock.getsockname()[0]
    except OSError:
        return "Offline"
    finally:
        sock.close()


def interface_ipv4(interface: str) -> str | None:
    """Return an interface IPv4 address using only the Python standard library."""
    sock: socket.socket | None = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        request = struct.pack("256s", interface[:15].encode("utf-8"))
        response = fcntl.ioctl(sock.fileno(), 0x8915, request)  # SIOCGIFADDR
        return socket.inet_ntoa(response[20:24])
    except OSError:
        pass
    finally:
        if sock:
            sock.close()
    executable = shutil.which("ip")
    if executable:
        try:
            result = subprocess.run(
                [executable, "-4", "-o", "addr", "show", "dev", interface],
                capture_output=True, text=True, timeout=0.4, check=False,
            )
            match = re.search(r"\binet\s+(\d+(?:\.\d+){3})/", result.stdout)
            if match:
                return match.group(1)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None


def default_interface() -> str | None:
    for line in read_text("/proc/net/route").splitlines()[1:]:
        fields = line.split()
        if len(fields) < 4:
            continue
        try:
            if fields[1] == "00000000" and int(fields[3], 16) & 0x2:
                return fields[0]
        except ValueError:
            continue
    return None


def wireless_quality() -> dict[str, tuple[int | None, float | None]]:
    quality: dict[str, tuple[int | None, float | None]] = {}
    for line in read_text("/proc/net/wireless").splitlines()[2:]:
        if ":" not in line:
            continue
        interface, values = line.split(":", 1)
        fields = values.split()
        try:
            link = float(fields[1].rstrip("."))
            signal_dbm = float(fields[2].rstrip("."))
            quality[interface.strip()] = (round(max(0, min(link / 70 * 100, 100))), signal_dbm)
        except (IndexError, ValueError):
            quality[interface.strip()] = (None, None)
    return quality


def wifi_ssid(interface: str) -> str | None:
    executable = shutil.which("iwgetid")
    if executable:
        try:
            result = subprocess.run(
                [executable, interface, "--raw"], capture_output=True, text=True,
                timeout=0.4, check=False,
            )
            if result.stdout.strip():
                return result.stdout.strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    executable = shutil.which("iw")
    if executable:
        try:
            result = subprocess.run(
                [executable, "dev", interface, "link"], capture_output=True,
                text=True, timeout=0.4, check=False,
            )
            match = re.search(r"^\s*SSID:\s*(.+)$", result.stdout, re.MULTILINE)
            if match:
                return match.group(1).strip()
        except (OSError, subprocess.TimeoutExpired):
            pass
    return None


def network_summary() -> dict[str, object]:
    ignored_prefixes = ("veth", "docker", "br-", "virbr", "tun", "tap")
    interfaces = [
        item.name for item in Path("/sys/class/net").iterdir()
        if item.name != "lo" and not item.name.startswith(ignored_prefixes)
    ] if Path("/sys/class/net").exists() else []
    qualities = wireless_quality()
    wifi_interfaces = [
        name for name in interfaces
        if Path(f"/sys/class/net/{name}/wireless").exists() or name in qualities
    ]
    active = default_interface()
    if active not in interfaces:
        active = None
    if not active:
        active = next((name for name in interfaces if read_text(f"/sys/class/net/{name}/operstate") == "up"), None)
    active_ip = interface_ipv4(active) if active else None
    if not active_ip:
        for candidate in interfaces:
            if read_text(f"/sys/class/net/{candidate}/operstate") != "up":
                continue
            candidate_ip = interface_ipv4(candidate)
            if candidate_ip:
                active, active_ip = candidate, candidate_ip
                break
    wifi_interface = next((name for name in wifi_interfaces if read_text(f"/sys/class/net/{name}/operstate") == "up"), None)
    wifi_interface = wifi_interface or (wifi_interfaces[0] if wifi_interfaces else None)
    ssid = wifi_ssid(wifi_interface) if wifi_interface else None
    signal_percent, signal_dbm = qualities.get(wifi_interface or "", (None, None))
    wifi_ip = interface_ipv4(wifi_interface) if wifi_interface else None
    wifi_connected = bool(wifi_interface and read_text(f"/sys/class/net/{wifi_interface}/operstate") == "up" and (ssid or wifi_ip))
    try:
        speed_mbps = int(read_text(f"/sys/class/net/{active}/speed")) if active else None
        if speed_mbps is not None and speed_mbps <= 0:
            speed_mbps = None
    except ValueError:
        speed_mbps = None
    return {
        "online": bool(active and active_ip),
        "interface": active,
        "connection": "Wi-Fi" if active in wifi_interfaces else "Ethernet" if active else "Offline",
        "ip": active_ip or "Offline",
        "hostname": socket.gethostname(),
        "speed_mbps": speed_mbps,
        "wifi": {
            "available": bool(wifi_interface),
            "connected": wifi_connected,
            "interface": wifi_interface,
            "ssid": ssid,
            "ip": wifi_ip,
            "signal_percent": signal_percent,
            "signal_dbm": signal_dbm,
        },
    }


def ros_summary(telemetry: dict[str, object] | None = None) -> dict[str, object]:
    telemetry = telemetry if isinstance(telemetry, dict) else robot_telemetry()
    graph = telemetry.get("ros_graph", {})
    graph = graph if isinstance(graph, dict) else {}
    updated = float(graph.get("updated", 0) or 0)
    fresh = time.time() - updated < 10
    return {
        "online": bool(fresh and graph.get("online")),
        "nodes": int(graph.get("nodes", 0)) if fresh else 0,
        "domain": os.environ.get("ROS_DOMAIN_ID", "30"),
    }


def robot_telemetry() -> dict[str, object]:
    default: dict[str, object] = {
        "available": False,
        "joints": {"available": False, "values": []},
        "end_effector": {"available": False, "frame": "arm5"},
        "motion": {"available": False, "linear_mps": 0.0, "angular_dps": 0.0},
        "command": {"available": False, "sequence": 0, "received": 0, "active": False},
        "battery": {"available": False, "voltage": None, "percent": None, "estimated": True},
        "host_battery": {"available": False, "voltage": None, "percent": None, "estimated": True},
        "speech": {"available": False, "text": "", "speaking": False, "started": 0},
        "mood": {"available": False, "name": "default", "sequence": 0, "received": 0},
        "activity": {"state": "idle", "label": "READY", "sequence": 0, "until": 0},
        "events": {"sequence": 0, "values": []},
    }
    try:
        data = json.loads(TELEMETRY_CACHE.read_text(encoding="utf-8"))
        alive = float(data.get("collector_alive", 0))
        data["available"] = time.time() - alive < 3
        return data
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return default


def collect_measurements() -> dict[str, object]:
    """Collect the values persisted by the background sampler."""
    load = os.getloadavg()[0]
    cpu_count = os.cpu_count() or 1
    return {
        "system": {
            "temperature": cpu_temperature(),
            "cpu_percent": min(round(load / cpu_count * 100), 100),
            "memory": memory(),
            "jetson_power": ina3221_power(),
            "tegrastats": TEGRASTATS.snapshot(),
        },
        "telemetry": robot_telemetry(),
        "timestamp": int(time.time()),
    }


class MeasurementSampler:
    """Persist measurements on schedule, independently of dashboard clients."""

    def __init__(self, interval: float = HISTORY_SAMPLE_SECONDS, collector=None, history=None) -> None:
        self.interval = interval
        self.collector = collector or collect_measurements
        self.history = history or HISTORY
        self.latest: dict[str, object] | None = None
        self.lock = threading.Lock()
        self.stopping = threading.Event()
        self.thread: threading.Thread | None = None

    def sample_once(self) -> dict[str, object]:
        payload = self.collector()
        self.history.record(payload)
        with self.lock:
            self.latest = payload
        return payload

    def _run(self) -> None:
        while not self.stopping.is_set():
            started = time.monotonic()
            try:
                self.sample_once()
            except Exception as error:  # Keep collection alive after transient sensor errors.
                print(f"History sampler error: {error}", flush=True)
            elapsed = time.monotonic() - started
            self.stopping.wait(max(0.1, self.interval - elapsed))

    def start(self) -> None:
        if self.thread and self.thread.is_alive():
            return
        self.stopping.clear()
        self.thread = threading.Thread(target=self._run, name="history-sampler", daemon=True)
        self.thread.start()

    def snapshot(self) -> dict[str, object]:
        with self.lock:
            latest = dict(self.latest) if self.latest else None
        return latest or self.sample_once()

    def stop(self) -> None:
        self.stopping.set()
        if self.thread and self.thread.is_alive():
            self.thread.join(timeout=max(2, self.interval + 1))


SAMPLER = MeasurementSampler()


def status() -> dict[str, object]:
    measurements = SAMPLER.snapshot()
    measurement_system = measurements.get("system", {})
    system = dict(measurement_system) if isinstance(measurement_system, dict) else {}
    disk = shutil.disk_usage("/")
    system.update({
        "disk_percent": round((disk.used / disk.total) * 100),
        "disk_free_gb": round(disk.free / 1024**3, 1),
        "uptime_seconds": int(float(read_text("/proc/uptime", "0").split()[0])),
    })
    telemetry = measurements.get("telemetry")
    if not isinstance(telemetry, dict):
        telemetry = robot_telemetry()
    return {
        "robot": {
            "name": "KruitbosRos",
            "platform": "Yahboom ROS 2 Robot",
            "serial": socket.gethostname().upper(),
            "software": read_text(str(Path.home() / "Version.txt"), "Version unavailable"),
        },
        "system": system,
        "network": network_summary(),
        "ros": ros_summary(telemetry),
        "telemetry": telemetry,
        "server_uptime": int(time.monotonic() - STARTED),
        "timestamp": int(measurements.get("timestamp", time.time())),
    }


class Handler(BaseHTTPRequestHandler):
    def do_GET(self) -> None:
        route = self.path.split("?", 1)[0]
        if route.startswith("/api/action-visual/"):
            name = route.removeprefix("/api/action-visual/")
            if name not in {"before.jpg", "during.jpg", "after.jpg"}:
                self.send_error(404, "Unknown action visual")
                return
            try:
                latest = json.loads((MANIPULATION_PROOF_DIR / "latest.json").read_text(encoding="utf-8"))
                phase = name.removesuffix(".jpg")
                image_path = Path(str(latest.get("frames", {}).get(phase, "")))
                if image_path.parent != MANIPULATION_PROOF_DIR or not image_path.is_file():
                    raise OSError("action frame unavailable")
                payload = image_path.read_bytes()
            except (OSError, TypeError, ValueError, json.JSONDecodeError):
                self.send_error(404, "No action visual available yet")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route.startswith("/api/manipulation-proof/"):
            name = route.removeprefix("/api/manipulation-proof/")
            if name not in {"pick.jpg", "place.jpg", "move.jpg", "stack.jpg"}:
                self.send_error(404, "Unknown manipulation proof")
                return
            try:
                payload = (MANIPULATION_PROOF_DIR / name).read_bytes()
            except OSError:
                self.send_error(404, "No manipulation proof available yet")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/map.png":
            try:
                payload = MAP_IMAGE.read_bytes()
            except OSError:
                self.send_error(404, "No live occupancy map")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/png")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/tracking.jpg":
            tracking = robot_telemetry().get("tracking", {})
            if not isinstance(tracking, dict) or not tracking.get("fresh"):
                self.send_error(404, "No fresh tracking image")
                return
            try:
                payload = TRACKING_IMAGE.read_bytes()
            except OSError:
                self.send_error(404, "No tracking image")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/camera.jpg":
            try:
                if time.time() - CAMERA_IMAGE.stat().st_mtime > 3.0:
                    raise OSError("stale camera frame")
                payload = CAMERA_IMAGE.read_bytes()
            except OSError:
                self.send_error(404, "No fresh camera frame")
                return
            self.send_response(200)
            self.send_header("Content-Type", "image/jpeg")
            self.send_header("Cache-Control", "no-store, no-cache, must-revalidate")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/services" or (route.startswith("/api/services/") and route.endswith("/logs")):
            manager_path = "/v1/services" + route.removeprefix("/api/services")
            self.proxy_service_manager("GET", manager_path)
            return
        if route == "/api/network/modes":
            self.proxy_service_manager("GET", "/v1/network/modes")
            return
        if route == "/api/navigation/library":
            payload = json.dumps(navigation_library()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/map/profiles":
            payload = json.dumps(map_profiles()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/dock":
            payload = json.dumps(DOCK_MONITOR.snapshot()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/status":
            payload = json.dumps(status()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/telemetry":
            payload = json.dumps(robot_telemetry()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/voice/state":
            telemetry = robot_telemetry()
            payload = json.dumps({
                "speech": telemetry.get("speech", {}),
                "activity": telemetry.get("activity", {}),
            }).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route in ("/api/standby", "/api/standby/config"):
            self.proxy_service_manager("GET", route.replace("/api/standby", "/v1/standby", 1))
            return
        if route == "/api/history":
            payload = json.dumps(HISTORY.snapshot()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/eyes/state":
            payload = json.dumps(eyes_kiosk_state()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/telemetry/stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            previous = ""
            try:
                for _ in range(300):
                    data = robot_telemetry()
                    signature_data = dict(data)
                    signature_data.pop("updated", None)
                    signature_data.pop("collector_alive", None)
                    graph = signature_data.get("ros_graph")
                    if isinstance(graph, dict):
                        signature_data["ros_graph"] = {key: value for key, value in graph.items() if key != "updated"}
                    signature = json.dumps(signature_data, sort_keys=True, separators=(",", ":"))
                    if signature != previous:
                        previous = signature
                        self.wfile.write(f"data: {json.dumps(data)}\n\n".encode("utf-8"))
                        self.wfile.flush()
                    time.sleep(1)
            except (BrokenPipeError, ConnectionResetError):
                pass
            return
        if route == "/api/version":
            payload = DASHBOARD_VERSION.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        self.send_error(404)

    def do_POST(self) -> None:
        route = self.path.split("?", 1)[0]
        origin = self.headers.get("Origin", "")
        if origin and not re.fullmatch(r"http://(?:127\.0\.0\.1|localhost)(?::\d+)?", origin):
            self.send_error(403, "Cross-origin control request rejected")
            return
        if route == "/api/lights":
            if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                self.send_error(415, "Light control requires application/json")
                return
            try:
                length = min(int(self.headers.get("Content-Length", "0")), 4096)
                body = json.loads(self.rfile.read(length) or b"{}")
                payload = json.dumps(set_dashboard_light(
                    body.get("preset", "auto"), body.get("brightness", 100)
                )).encode("utf-8")
                status_code = 200
            except (RuntimeError, ValueError, TypeError, json.JSONDecodeError) as error:
                payload = json.dumps({"error": str(error)}).encode("utf-8")
                status_code = 409
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/service-profiles/standard/restart":
            if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                self.send_error(415, "Service controls require application/json")
                return
            try:
                length = min(int(self.headers.get("Content-Length", "0")), 4096)
                self.rfile.read(length)
                payload = json.dumps(restart_standard_profile()).encode("utf-8")
                status_code = 200
            except RuntimeError as error:
                payload = json.dumps({"error": str(error)}).encode("utf-8")
                status_code = 409
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/voice/wake":
            if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                self.send_error(415, "Voice wake requires application/json")
                return
            try:
                payload = json.dumps(wake_voice()).encode("utf-8")
                status_code = 200
            except RuntimeError as error:
                payload = json.dumps({"error": str(error)}).encode("utf-8")
                status_code = 409
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/map/save":
            if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                self.send_error(415, "Map save requires application/json")
                return
            try:
                payload = json.dumps(save_live_map()).encode("utf-8")
                status_code = 200
            except RuntimeError as error:
                payload = json.dumps({"error": str(error)}).encode("utf-8")
                status_code = 409
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route.startswith("/api/map/profiles/"):
            if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                self.send_error(415, "Map profile control requires application/json")
                return
            command = route.rsplit("/", 1)[-1]
            try:
                length = min(int(self.headers.get("Content-Length", "0")), 4096)
                body = json.loads(self.rfile.read(length) or b"{}")
                profile_id = str(body.get("id", ""))
                if command == "capture":
                    result = capture_map_profile(str(body.get("name", "")), profile_id)
                elif command == "activate":
                    result = activate_map_profile(profile_id)
                elif command == "default":
                    result = set_default_map_profile(profile_id)
                elif command == "delete":
                    result = delete_map_profile(profile_id)
                else:
                    self.send_error(404)
                    return
                payload = json.dumps(result).encode("utf-8")
                status_code = 200
            except (OSError, RuntimeError, ValueError, TypeError, json.JSONDecodeError) as error:
                payload = json.dumps({"error": str(error)}).encode("utf-8")
                status_code = 409
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route in ("/api/navigation/dock", "/api/navigation/undock"):
            if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                self.send_error(415, "Dock control requires application/json")
                return
            try:
                length = min(int(self.headers.get("Content-Length", "0")), 4096)
                self.rfile.read(length)
                payload = json.dumps(dock_command(route.rsplit("/", 1)[-1])).encode("utf-8")
                status_code = 200
            except (OSError, RuntimeError, ValueError, TypeError, json.JSONDecodeError) as error:
                payload = json.dumps({"error": str(error)}).encode("utf-8")
                status_code = 409
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route in ("/api/navigation/initial-pose", "/api/navigation/goal", "/api/navigation/waypoints", "/api/navigation/cancel"):
            if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                self.send_error(415, "Navigation control requires application/json")
                return
            try:
                length = min(int(self.headers.get("Content-Length", "0")), 65536)
                body = json.loads(self.rfile.read(length) or b"{}")
                action = route.rsplit("/", 1)[-1]
                result = navigation_command(
                    action, float(body.get("x", 0)), float(body.get("y", 0)),
                    float(body.get("yaw", 0)), body.get("waypoints"),
                )
                payload = json.dumps(result).encode("utf-8")
                status_code = 200
            except (RuntimeError, ValueError, TypeError, json.JSONDecodeError) as error:
                payload = json.dumps({"error": str(error)}).encode("utf-8")
                status_code = 409
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route in ("/api/navigation/library/save", "/api/navigation/library/delete"):
            if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                self.send_error(415, "Navigation library control requires application/json")
                return
            try:
                length = min(int(self.headers.get("Content-Length", "0")), 65536)
                body = json.loads(self.rfile.read(length) or b"{}")
                if route.endswith("/save"):
                    result = save_navigation_item(
                        body.get("name", ""), body.get("kind", ""), body.get("pose"),
                        body.get("waypoints"), str(body.get("role", "place")),
                    )
                else:
                    result = delete_navigation_item(str(body.get("name", "")), str(body.get("kind", "")))
                payload = json.dumps(result).encode("utf-8")
                status_code = 200
            except (OSError, ValueError, TypeError, json.JSONDecodeError) as error:
                payload = json.dumps({"error": str(error)}).encode("utf-8")
                status_code = 409
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route.startswith("/api/services/") or route.startswith("/api/service-profiles/") or route in ("/api/service-stack/stop", "/api/network/modes", "/api/explore/save-stop", "/api/explore/resume", "/api/reboot/minimal-once", "/api/standby/enter", "/api/standby/exit", "/api/standby/config"):
            if not self.headers.get("Content-Type", "").lower().startswith("application/json"):
                self.send_error(415, "Service controls require application/json")
                return
            manager_path = route.replace("/api/services", "/v1/services", 1)
            manager_path = manager_path.replace("/api/service-profiles", "/v1/profiles", 1)
            manager_path = manager_path.replace("/api/service-stack", "/v1/stack", 1)
            manager_path = manager_path.replace("/api/network/modes", "/v1/network/modes", 1)
            manager_path = manager_path.replace("/api/explore", "/v1/explore", 1)
            manager_path = manager_path.replace("/api/reboot/minimal-once", "/v1/profiles/minimal-once/reboot", 1)
            manager_path = manager_path.replace("/api/standby", "/v1/standby", 1)
            length = min(int(self.headers.get("Content-Length", "0")), 4096)
            proxy_timeout = 90 if route in ("/api/standby/enter", "/api/standby/exit") else 30
            self.proxy_service_manager("POST", manager_path, self.rfile.read(length), timeout=proxy_timeout)
            return
        if route == "/api/activity/touch":
            record_activity()
            payload = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route in ("/api/eyes/open", "/api/eyes/close"):
            payload = json.dumps(open_eyes_kiosk() if route.endswith("/open") else close_eyes_kiosk()).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route in ("/api/eyes/pinch", "/api/mouth/pinch"):
            try:
                reaction = speak_mouth_pinch_reaction() if route == "/api/mouth/pinch" else speak_pinch_reaction()
                payload = json.dumps(reaction).encode("utf-8")
                status_code = 200
            except RuntimeError as error:
                payload = json.dumps({"error": str(error)}).encode("utf-8")
                status_code = 503
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route in ("/api/eyes/angry-wiggle", "/api/eyes/red-lunge"):
            # This endpoint can move the chassis and is intended only for the
            # native Eyes kiosk running on the robot itself.
            if self.client_address[0] not in ("127.0.0.1", "::1"):
                self.send_error(403, "Angry wiggle is local-only")
                return
            try:
                action = "red-lunge" if route.endswith("/red-lunge") else "angry-wiggle"
                payload = json.dumps(queue_dashboard_motion(action)).encode("utf-8")
                status_code = 200
            except (RuntimeError, ValueError) as error:
                payload = json.dumps({"error": str(error)}).encode("utf-8")
                status_code = 503
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/face/hiccup-jolt":
            if self.client_address[0] not in ("127.0.0.1", "::1"):
                self.send_error(403, "Hiccup motion is local-only")
                return
            try:
                payload = json.dumps(queue_dashboard_motion("hiccup-jolt")).encode("utf-8")
                status_code = 200
            except (RuntimeError, ValueError) as error:
                payload = json.dumps({"error": str(error)}).encode("utf-8")
                status_code = 503
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/face/wake-motion":
            if self.client_address[0] not in ("127.0.0.1", "::1"):
                self.send_error(403, "Wake motion is local-only")
                return
            try:
                payload = json.dumps(queue_dashboard_motion("wake-stretch")).encode("utf-8")
                status_code = 200
            except (RuntimeError, ValueError) as error:
                payload = json.dumps({"error": str(error)}).encode("utf-8")
                status_code = 503
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route.startswith("/api/face/"):
            try:
                action = route.removeprefix("/api/face/")
                payload = json.dumps(face_interaction(action)).encode("utf-8")
                status_code = 200
            except (RuntimeError, ValueError) as error:
                payload = json.dumps({"error": str(error)}).encode("utf-8")
                status_code = 400
            self.send_response(status_code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
            return
        if route == "/api/exit":
            payload = b'{"ok": true}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

            def close_dashboard() -> None:
                """Stop the native QML kiosk through its process owner."""
                connection: HTTPConnection | None = None
                try:
                    connection = HTTPConnection(
                        SERVICE_MANAGER_HOST, SERVICE_MANAGER_PORT, timeout=10
                    )
                    connection.request(
                        "POST",
                        "/v1/services/kiosk/stop",
                        body=b"{}",
                        headers={
                            "Content-Type": "application/json",
                            "X-M3-Service-Token": read_text(str(SERVICE_MANAGER_TOKEN)),
                        },
                    )
                    connection.getresponse().read()
                except OSError:
                    pass
                finally:
                    if connection is not None:
                        connection.close()

            threading.Timer(0.25, close_dashboard).start()
            return
        self.send_error(404)

    def proxy_service_manager(self, method: str, path: str, body: bytes | None = None, timeout: float = 30) -> None:
        # Each child in a bundle deliberately gets up to five seconds for a
        # clean ROS process-group exit before escalation. Larger bundles stop
        # sequentially, so keep the localhost proxy window long enough to
        # report the actual result instead of a misleading timeout.
        connection = HTTPConnection(SERVICE_MANAGER_HOST, SERVICE_MANAGER_PORT, timeout=timeout)
        try:
            headers = {"X-M3-Service-Token": read_text(str(SERVICE_MANAGER_TOKEN))}
            if body is not None:
                headers["Content-Type"] = "application/json"
            connection.request(method, path, body=body, headers=headers)
            response = connection.getresponse()
            payload = response.read()
            self.send_response(response.status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        except OSError:
            payload = b'{"error":"Robot service manager is unavailable"}'
            self.send_response(503)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)
        finally:
            connection.close()

    def log_message(self, fmt: str, *args: object) -> None:
        if self.path.startswith("/api/") and args and str(args[1]) == "200":
            return
        super().log_message(fmt, *args)


if __name__ == "__main__":
    port = int(os.environ.get("M3_DASHBOARD_PORT", "8765"))
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Default map: {ensure_default_map_profile_loaded()}", flush=True)
    TEGRASTATS.start()
    SAMPLER.start()
    STANDBY_IDLE_MONITOR.start()
    DOCK_MONITOR.start()

    def stop_server(_signum: int, _frame: object) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop_server)
    print(f"KruitbosRos dashboard: http://127.0.0.1:{port}", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        STANDBY_IDLE_MONITOR.stop()
        DOCK_MONITOR.stop()
        SAMPLER.stop()
        TEGRASTATS.stop()
        server.server_close()
