from .models import Region

# Schaefer 2018, 100 parcels / 7 networks, FSL MNI152 1 mm centroids.
# Source: CBIG Centroid_coordinates/Schaefer2018_100Parcels_7Networks_order_FSLMNI152_1mm.Centroid_RAS.csv
SOURCE = "https://github.com/ThomasYeoLab/CBIG/tree/master/stable_projects/brain_parcellation/Schaefer2018_LocalGlobal/Parcellations/MNI/Centroid_coordinates"
# Balanced subset across hemispheres and networks. IDs retain the atlas label index.
_ROWS = [
(1,"7Networks_LH_Vis_1",-26,-34,-17),(51,"7Networks_RH_Vis_1",32,-31,-22),
(10,"7Networks_LH_SomMot_1",-53,-23,8),(59,"7Networks_RH_SomMot_1",53,-16,7),
(16,"7Networks_LH_DorsAttn_Post_1",-47,-58,-13),(67,"7Networks_RH_DorsAttn_Post_1",50,-62,16),
(24,"7Networks_LH_SalVentAttn_ParOper_1",-59,-38,29),(74,"7Networks_RH_SalVentAttn_TempOccPar_1",58,-42,13),
(31,"7Networks_LH_Limbic_OFC_1",-14,32,-20),(79,"7Networks_RH_Limbic_OFC_1",12,35,-20),
(34,"7Networks_LH_Cont_Par_1",-37,-53,46),(81,"7Networks_RH_Cont_Par_1",57,-39,44),
(38,"7Networks_LH_Default_Temp_1",-55,-4,-20),(90,"7Networks_RH_Default_Par_1",55,-51,31),
(44,"7Networks_LH_Default_PFC_3",-6,47,0),(96,"7Networks_RH_Default_PFCdPFCm_1",7,48,1),
(5,"7Networks_LH_Vis_5",-5,-92,-2),(55,"7Networks_RH_Vis_5",8,-76,5),
(23,"7Networks_LH_DorsAttn_FEF_1",-26,-3,59),(73,"7Networks_RH_DorsAttn_FEF_1",28,-3,59),
]

def regions() -> list[Region]:
    result = []
    for idx, name, x, y, z in _ROWS:
        parts = name.split("_")
        result.append(Region(region_id=f"S100-{idx:03}", canonical_name=name,
            hemisphere="L" if parts[1] == "LH" else "R", network=parts[2],
            parent_region_id=f"group:{parts[1]}:{parts[2]}",
            coordinates=(x,y,z), coordinate_space="FSL MNI152 RAS mm", provenance=SOURCE))
    return result

def children(parent_id: str | None = None) -> list[dict]:
    """Navigation groups are derived from the atlas labels."""
    if parent_id is None:
        return [{"id":"atlas:Schaefer2018","label":"Schaefer 2018","kind":"atlas"}]
    if parent_id == "atlas:Schaefer2018":
        return [{"id":"hemisphere:L","label":"Left","kind":"hemisphere"},
                {"id":"hemisphere:R","label":"Right","kind":"hemisphere"}]
    if parent_id in ("hemisphere:L", "hemisphere:R"):
        side = "LH" if parent_id.endswith("L") else "RH"
        networks = sorted({r.network for r in regions() if r.parent_region_id.startswith("group:"+side+":")})
        return [{"id":f"group:{side}:{n}","label":n,"kind":"network"} for n in networks]
    return [{"id":r.region_id,"label":r.canonical_name,"kind":"parcel"}
            for r in regions() if r.parent_region_id == parent_id]

