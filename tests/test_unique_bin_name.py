from ayon_premiere.api.lib import get_unique_bin_name


def test_first_bin_gets_001():
    assert get_unique_bin_name([], "sh010_plate") == "sh010_plate_001"


def test_next_number_after_highest_existing():
    bins = ["sh010_plate_003", "sh010_plate_001", "sh020_plate_007"]
    assert get_unique_bin_name(bins, "sh010_plate") == "sh010_plate_004"


def test_renamed_bin_with_text_suffix_is_ignored():
    bins = ["sh010_plate_001", "sh010_plate_old"]
    assert get_unique_bin_name(bins, "sh010_plate") == "sh010_plate_002"
