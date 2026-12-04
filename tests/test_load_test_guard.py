"""The load probe must never be pointed at a production database."""
import pytest

from tools.load_test import check_target


def test_requires_a_url():
    with pytest.raises(SystemExit):
        check_target(None)


def test_refuses_remote_host():
    with pytest.raises(SystemExit):
        check_target('mysql+pymysql://u:p@db.prod.example/vizhi_edge_staging')


def test_refuses_non_staging_name():
    with pytest.raises(SystemExit):
        check_target('mysql+pymysql://u:p@127.0.0.1/vizhi_edge')


def test_accepts_local_staging():
    assert check_target('mysql+pymysql://u:p@127.0.0.1:3306/vizhi_edge_staging') is None
