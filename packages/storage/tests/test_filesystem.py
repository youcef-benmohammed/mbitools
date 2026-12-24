from pathlib import Path

from mbitools_storage.filesystem import Mount, describe, detect, parse_mountinfo

MOUNTINFO = rb"""22 1 8:1 / / rw,relatime shared:1 - ext4 /dev/sda1 rw
30 22 0:40 / /lustre rw,noatime shared:2 master:3 - lustre mds@tcp:/fs rw,flock
31 30 0:41 / /lustre/with\040space ro - nfs4 server:/x ro
malformed
"""


def test_parse_mountinfo() -> None:
    assert parse_mountinfo(MOUNTINFO) == [
        Mount(b"/", "ext4", ("rw", "relatime")),
        Mount(b"/lustre", "lustre", ("rw", "noatime")),
        Mount(b"/lustre/with space", "nfs4", ("ro",)),
    ]


def test_describe_uses_the_innermost_mount() -> None:
    mounts = parse_mountinfo(MOUNTINFO)
    lustre = describe(b"/lustre/project", mounts)
    assert (lustre.type, lustre.options) == ("lustre", ("rw", "noatime"))
    assert describe(b"/lustre-other", mounts).type == "ext4"
    assert describe(b"/lustre/with space/a", mounts).type == "nfs4"


def test_describe_lists_only_mounts_below_the_root() -> None:
    mounts = parse_mountinfo(MOUNTINFO)
    assert describe(b"/", mounts).nested_mounts == {b"/lustre", b"/lustre/with space"}
    assert describe(b"/lustre", mounts).nested_mounts == {b"/lustre/with space"}
    assert describe(b"/lust", mounts).nested_mounts == frozenset()


def test_last_mount_at_the_same_point_wins() -> None:
    mounts = [Mount(b"/a", "autofs", ()), Mount(b"/a", "nfs4", ())]
    assert describe(b"/a", mounts).type == "nfs4"


def test_missing_mount_table_leaves_facts_unknown() -> None:
    filesystem = describe(b"/data", [])
    assert filesystem.type is None
    assert filesystem.nested_mounts == frozenset()


def test_detect_on_this_machine(tmp_path: Path) -> None:
    assert detect(bytes(tmp_path)).type
