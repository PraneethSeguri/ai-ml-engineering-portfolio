import pandas as pd
import pytest

from src import data as data_mod


def test_load_raw_dataframe_shape_and_columns():
    df = data_mod.load_raw_dataframe()
    assert isinstance(df, pd.DataFrame)
    assert "diagnosis" in df.columns
    # breast cancer wisconsin dataset: 569 samples, 30 features + target
    assert df.shape == (569, 31)
    assert df["diagnosis"].isin([0, 1]).all()


def test_get_target_names():
    names = data_mod.get_target_names()
    assert names == ["malignant", "benign"]


def test_split_dataset_proportions_and_no_overlap():
    df = data_mod.load_raw_dataframe()
    splits = data_mod.split_dataset(df, test_size=0.2, val_size=0.1, random_state=42)

    total = len(df)
    n_train = len(splits["X_train"])
    n_val = len(splits["X_val"])
    n_test = len(splits["X_test"])

    assert n_train + n_val + n_test == total
    # roughly 70/10/20 split, allow rounding slack
    assert abs(n_test / total - 0.2) < 0.02
    assert abs(n_val / total - 0.1) < 0.02

    # no index overlap between splits (no data leakage across splits)
    train_idx = set(splits["X_train"].index)
    val_idx = set(splits["X_val"].index)
    test_idx = set(splits["X_test"].index)
    assert train_idx.isdisjoint(val_idx)
    assert train_idx.isdisjoint(test_idx)
    assert val_idx.isdisjoint(test_idx)

    # labels align with features row-for-row
    assert list(splits["X_train"].index) == list(splits["y_train"].index)


def test_split_dataset_is_stratified():
    df = data_mod.load_raw_dataframe()
    splits = data_mod.split_dataset(df, test_size=0.2, val_size=0.1, random_state=42)

    overall_rate = df["diagnosis"].mean()
    train_rate = splits["y_train"].mean()
    test_rate = splits["y_test"].mean()

    # stratified split should preserve class balance within ~5 percentage points
    assert abs(train_rate - overall_rate) < 0.05
    assert abs(test_rate - overall_rate) < 0.05


def test_split_dataset_rejects_invalid_sizes():
    df = data_mod.load_raw_dataframe()
    with pytest.raises(ValueError):
        data_mod.split_dataset(df, test_size=0.6, val_size=0.6)
    with pytest.raises(ValueError):
        data_mod.split_dataset(df, test_size=1.5)
