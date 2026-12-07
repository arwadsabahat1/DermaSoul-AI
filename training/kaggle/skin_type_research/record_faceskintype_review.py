"""Hash-bound visual suitability decisions; never adjudicates clinical labels."""
import json
from pathlib import Path
from curate_faceskintype import RUN, save, sha

# Numbers refer exclusively to the sealed, class-blinded review-v2 sheets.
# A grouping is a conservative matching photograph/capture-composition link,
# not an assertion of a person's identity.
EXCLUSIONS = {
    "severe_geometric_distortion_or_insufficient_detail": [24,44,56,60,61,62,66,70,105,106,139,143,166,167,168,169,170,174,199,200,211,228,233,236,239,248,250,259,261,266,274,275,279,283,285,287,294,295,298,300,309,315,316,331,340,341,348,353,359,360,369,370],
    "text_watermark_graphic_or_editorial_layout": [69,74,75,218,232,235,243,245,268,276,302,303,304,314,321,324,326,328,336,343,350,355,357],
    "skin_obscured_by_application_or_object": [146,227,252,263,270,289,310,325,332,365],
    "uncertain_suitability_at_preview_resolution": [67],
}
RELATED = [
    [0,68,73,80,164,165], [1,43], [4,5], [8,178],
    [12,13,14,21,173], [23,25,28,29,189], [26,191],
    [27,32,33,35,36,37,38,39,188,190], [40,41],
    [45,46,47], [48,49], [51,58,59], [52,53,54,64,65],
    [55,57], [76,77], [79,71], [94,95,96],
    [108,110], [116,118,119,120,121,122,123,129,130],
    [137,138,140,141], [148,149,151], [183,184],
    [0,201,202,219,305,312], [23,192], [52,194,197],
    [48,195], [51,196], [97,207], [98,208], [94,205,210],
    [136,214,215,216], [20,251,260,282], [75,321],
    [241,274], [283,350], [238,306], [297,330], [291,379],
    [23,386], [26,387], [27,388], [35,390], [45,392],
    [105,106,267,399], [406,482], [407,483], [408,484,485],
    [412,413,417], [414,453,454], [425,457],
    [434,478,479,575], [449,487,495,552], [450,493,494],
    [444,500], [411,553], [492,528], [509,567], [501,564],
]
EXCLUSIONS["severe_geometric_distortion_or_insufficient_detail"] += [394,435,439,444,476,500,503,515,520,534]
EXCLUSIONS["text_watermark_graphic_or_editorial_layout"] += [417,438,512,529,535,543,558,561,565,567,570]
EXCLUSIONS["skin_obscured_by_application_or_object"] += [431,470,536,537,547,548,559]
EXCLUSIONS["uncertain_suitability_at_preview_resolution"] += [462,531,563]
EXCLUSIONS["severe_geometric_distortion_or_insufficient_detail"] += [591,595,606,607,608,611,612,613,617,618,620,622,623,655,658,659,662,667,699,707,722,740]
EXCLUSIONS["text_watermark_graphic_or_editorial_layout"] += [576,578,584,615,619,626,629,630,634,636,645,696,710,711,715,727,734,767]
EXCLUSIONS["skin_obscured_by_application_or_object"] += [601,638,642,647,668,698]
EXCLUSIONS["uncertain_suitability_at_preview_resolution"] += [649,663,737]
RELATED += [[434,665,666,669,725], [415,721], [428,679], [429,681,682],
            [458,701], [440,706], [452,693], [449,694,695,696],
            [444,689], [0,311], [451,630], [459,699,722],
            [425,676], [423,596], [492,528], [651,504],
            [757,760], [764,767], [730,736,744]]
EXCLUSIONS["severe_geometric_distortion_or_insufficient_detail"] += [769,771,773,774,777,779,789,790,793,794,795,796,798,799,800,801,803,804,812,815,817,818,819,820,821,823,825,827,829,830,831,832,833,835,836,837,839,840,841,912,915,922,923,924,925,926,929,932,933,936,938,939,941,943,945,947,953]
EXCLUSIONS["text_watermark_graphic_or_editorial_layout"] += [822,955]
EXCLUSIONS["uncertain_suitability_at_preview_resolution"] += [783,797,802,807,808,809,811,813,814,824,948]
RELATED += [[768,771,777], [776,842], [812,823], [805,806],
            [854,855,876], [6,848], [849,909], [890,891],
            [896,901], [907,908], [915,945],
            [23,745,747,748,749,750,877,878,883,887,888,889,892,893,897,899,903,904,910],
            [730,736,744,780,781,782,788,805,806,826,828,843,845,847,856,857,858,859,861,862,863,864,865,866,867,868,869,870,871,872,873,874],
            [26,752,879,880,881,882,884], [885,886]]
EXCLUSIONS["severe_geometric_distortion_or_insufficient_detail"] += [960,962,963,964,967,968,969,970,971,972,974,975,976,977,978,981,984,985,989,990,991,994,995,997,1002,1003,1004,1007,1009,1010,1011,1013,1014,1015,1021,1031,1055,1060,1061,1069,1077,1081,1086,1087,1089,1091,1095,1106,1114,1120,1122,1125,1130,1133,1135,1137,1138,1140,1141,1147,1149]
EXCLUSIONS["text_watermark_graphic_or_editorial_layout"] += [961,1072,1092,1096,1097,1115,1128,1131,1145]
EXCLUSIONS["uncertain_suitability_at_preview_resolution"] += [979,980,982,983,1005,1008,1116,1126]
RELATED += [[979,980], [982,983], [1019,1025], [1035,25],
            [1033,23], [1034,23], [1038,1040,23], [1039,23], [1043,23],
            [1048,23], [1050,27], [1051,27], [1052,26],
            [1041,890], [1012,730], [1001,730], [1006,730],
            [1018,730], [1020,730], [1026,730], [1027,730], [1028,730], [1029,730], [1030,730],
            [1044,26], [1036,1042], [1045,1046],
            [1073,1108], [297,1144], [305,311]]
EXCLUSIONS["severe_geometric_distortion_or_insufficient_detail"] += [1152,1153,1154,1156,1157,1158,1164,1165,1167,1174,1187,1188,1190,1192,1193,1194,1195,1198,1205,1206,1208,1215,1222,1223,1225,1226,1238]
EXCLUSIONS["text_watermark_graphic_or_editorial_layout"] += [1161,1169,1170,1183,1203,1210,1214,1220,1221,1230,1231,1240,1243]
EXCLUSIONS["skin_obscured_by_application_or_object"] += [1216,1224]
EXCLUSIONS["uncertain_suitability_at_preview_resolution"] += [1185,1211,1219,1227,1229,1234,1245]
RELATED += [[532,1178], [105,1176], [624,1184], [1107,1191], [1220,1240],
            [434,575], [434,725], [414,454]]
REVIEWED_PAGES = list(range(26))


def record():
    draft_path = RUN / "curation-draft-v2.json"
    draft = json.loads(draft_path.read_text())
    numbers = {g["review_number"] for g in draft["groups"]}
    excluded = {}
    for reason, ids in EXCLUSIONS.items():
        for number in ids:
            if number not in numbers or number in excluded:
                raise ValueError("Unknown or multiply excluded representative")
            excluded[number] = reason
    assert all(set(group) <= numbers and len(set(group)) == len(group) for group in RELATED)
    reviewed = {number for page in REVIEWED_PAGES for number in draft["pages"][page]["numbers"]}
    assert set(excluded) <= reviewed
    for page in REVIEWED_PAGES:
        p = draft["pages"][page]
        assert sha(RUN / "review-v2" / p["file"]) == p["sha256"]
    save(RUN / "visual-review.json", {
        "draft_sha256": sha(draft_path), "reviewed_pages": REVIEWED_PAGES,
        "pages": [draft["pages"][p] for p in REVIEWED_PAGES],
        "all_representatives_reviewed": reviewed == numbers,
        "reviewed_representatives": len(reviewed), "total_representatives": len(numbers),
        "method": "Direct visual inspection of every listed bounded preview, blinded to labels and predictions; photo-composition grouping without identity inference.",
        "suitability_only_not_clinical_label_verification": True,
        "exclusions": [{"review_number": n, "sha256": draft["groups"][n]["representative"]["sha256"], "reason": reason}
                       for n, reason in sorted(excluded.items())],
        "conservative_visual_related_groups": RELATED,
        "source_deletions": 0, "clinical_labels_changed": 0,
    })
    print(json.dumps({"reviewed": len(reviewed), "total": len(numbers), "explicit_exclusions": len(excluded)}))


if __name__ == "__main__":
    record()
