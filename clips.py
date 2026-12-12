"""Stock footage catalog and reproducible downloader (all files from Commons)."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess


# Display name, path on upload.wikimedia.org, optional start/duration to isolate
# a continuous shot, and whether to prefer the smaller Wikimedia transcode.
CATALOG = (
    ("Approach Road", "9/9b/MD-355_and_MD-124_Gaithersburg_MD_2022-07-30_11-07-03_1.webm", None, True),
    ("Forklift Yard", "a/ae/JFC-UA_Service_Members_Train_NGOs%2C_Liberians_on_Forklift_150110-A-YW926-001.webm", (79, 11), False),
    ("Pedestrian Crossing", "5/53/Shibuya_Crossing%2C_Tokyo%2C_Japan_%28video%29.webm", None, True),
    ("Interchange", "9/90/Jane_M._Byrne_Interchange_Traffic.webm", None, True),
    ("Street Junction", "2/21/A_intersection_with_traffic_in_Chiang_Mai%2C_Thailand.ogv", None, True),
    ("Lakeside Road", "d/d5/Lake_Shore_Drive_Traffic.webm", None, True),
    ("Loading Docks", "7/75/Amazon_warehouse_BHX4_loading_docks_1.webm", None, False),
    ("Robot Corridor", "9/91/TUG_hospital_delivery_robot_at_UPMC.webm", None, True),
    ("Laser Cutting", "f/f9/Industrieel_Lasersnijden.ogv", None, False),
    ("Welding Station", "8/8a/Automatic_butt-welding_machine.webm", None, False),
    ("Chain Line", "3/37/Automatic_chain_making_machine.webm", None, False),
    ("Bottle Capping", "a/ae/Capping_machine_in_action.webm", None, False),
    ("Annealing Furnace", "9/9e/CER_annealing_furnace.webm", None, False),
    ("Labeling Robot", "e/ed/Gigaset_Smartphone_Production_V_Attaching_the_Label.webm", None, False),
    ("Pallet Transport", "f/f9/Fahrerloses_Transportsystem_Deichsel_Hochhubwagen%2C_Jungheinrich_ERC_215a%2C_im_ICE-Instandhaltungswerk_K%C3%B6ln-Nippes.webm", None, True),
    ("Service Vehicle", "7/7d/Automated_side_loader_operation.webm", None, True),
)


def download(index, entry):
    name, key, _, prefer_small = entry
    destination = Path("clips") / f"cam-{index:02}.source"
    if destination.is_file() and destination.stat().st_size:
        return
    if index == 2 and Path("clips/forklift.webm").is_file():
        shutil.copyfile("clips/forklift.webm", destination)
        return
    base = "https://upload.wikimedia.org/wikipedia/commons/"
    original = base + key
    small = base + "transcoded/" + key + "/" + key.rsplit("/", 1)[1] + ".480p.vp9.webm"
    partial = destination.with_suffix(".part")
    try:
        for url in ([small, original] if prefer_small else [original]):
            try:
                subprocess.run(["curl", "--ipv4", "--fail", "--location", "--silent", "--show-error",
                                "--retry", "2", "--retry-max-time", "20", "--max-time", "45",
                                "--user-agent", "GuardexMiniNVR/1.0 (local demo asset setup)",
                                "--output", str(partial), url], check=True)
                if not partial.stat().st_size:
                    raise OSError("empty response")
                partial.replace(destination)
                print(f"CAM-{index:02} {name}: {destination.stat().st_size / 1e6:.1f} MB", flush=True)
                return
            except (OSError, subprocess.CalledProcessError):
                if url == original:
                    raise
    finally:
        partial.unlink(missing_ok=True)


if __name__ == "__main__":
    Path("clips").mkdir(exist_ok=True)
    with ThreadPoolExecutor(max_workers=3) as pool:
        tasks = [pool.submit(download, index, entry) for index, entry in enumerate(CATALOG, 1)]
        failed = []
        for index, task in enumerate(tasks, 1):
            try:
                task.result()
            except (OSError, subprocess.CalledProcessError):
                failed.append(f"CAM-{index:02}")
        if failed:
            raise SystemExit("Download failed: " + ", ".join(failed) + ". Re-run to retry missing clips.")
