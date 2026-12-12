"""Generate synthetic Unity v9 test data in memory without installing a client."""
from __future__ import annotations

import copy
import struct
from PIL import Image

from app.assets.card_bundle import NATIVE_PROFILE, exports, read_bundle, rgba_tree, texture_image
from app.assets.legacy_pc import header_info, pack, rebuild_v9_objects, repack_serialized, unpack

SIZES = {"_1_01": (128, 128), "_1_02": (128, 256), "_1_03": (256, 256), "_3_01": (1024, 1024)}


def write_node(w, nodes):
    for i, n in enumerate(nodes):
        children = 0
        for child in nodes[i + 1:]:
            if child.m_Level <= n.m_Level:
                break
            if child.m_Level == n.m_Level + 1:
                children += 1
        w.write_string_to_null(n.m_Type)
        w.write_string_to_null(n.m_Name)
        w.write_bytes(struct.pack("<6i", n.m_ByteSize, i, n.m_TypeFlags, n.m_Version, n.m_MetaFlag, children))


def serialize(objects, externals):
    from UnityPy.streams import EndianBinaryWriter
    m, d = EndianBinaryWriter(endian="<"), EndianBinaryWriter(endian="<")
    # Unity 3.5 looks up path IDs in order. Keep the AssetBundle index (ID 1)
    # ahead of its prefabs even when the caller constructs it last.
    objects = sorted(objects, key=lambda entry: entry[0])
    m.write_string_to_null("3.5.6f4")
    m.write_int(7)
    schemas = {}
    for _, type_id, _, nodes, _ in objects:
        schemas.setdefault(type_id, nodes)
    m.write_int(len(schemas))
    for type_id, nodes in sorted(schemas.items()):
        m.write_int(type_id)
        write_node(m, nodes)
    m.write_int(0)  # 32-bit path IDs
    m.write_int(len(objects))
    for path_id, type_id, cls_id, _, raw in objects:
        m.write_bytes(struct.pack("<iIIiHH", path_id, d.Position, len(raw), type_id, cls_id, 0))
        d.write_bytes(raw)
        d.align_stream(8)
    m.write_int(len(externals))
    for external in externals:
        external.write(type("Header", (), {"version": 9})(), m)
    m.write_string_to_null("")
    off = (20 + len(m.bytes) + 15) & ~15
    return (struct.pack(">IIII", len(m.bytes), off + len(d.bytes), 9, off)
            + b"\0" * 4 + m.bytes).ljust(off, b"\0") + d.bytes


def encode(value, schema) -> bytes:
    from UnityPy.helpers.TypeTreeHelper import write_typetree
    from UnityPy.streams import EndianBinaryWriter

    return write_typetree(value, schema, EndianBinaryWriter(endian="<")).bytes


def texture_bundle(width=16, height=16, name="chara_test", texture_format=4):
    """Generate our own legacy recursive Texture2D schema and v9 object table."""
    def node(kind, name, size=-1, flags=0, children=()):
        return kind, name, size, flags, children
    def string_node(name):
        return node("string", name, flags=0x8000, children=[node("Array", "Array", children=[
            node("int", "size", 4), node("char", "data", 1)])])
    tree = node("Texture2D", "Base", children=[string_node("m_Name"),
        *[node("int", n, 4) for n in ("m_Width", "m_Height", "m_CompleteImageSize", "m_TextureFormat")],
        node("bool", "m_MipMap", 1), node("bool", "m_IsReadable", 1), node("bool", "m_ReadAllowed", 1, 0x4000),
        node("int", "m_ImageCount", 4), node("int", "m_TextureDimension", 4),
        node("GLTextureSettings", "m_TextureSettings", children=[node("int", "m_FilterMode", 4),
            node("int", "m_Aniso", 4), node("float", "m_MipBias", 4), node("int", "m_WrapMode", 4)]),
        node("int", "m_LightmapFormat", 4), node("int", "m_ColorSpace", 4),
        node("TypelessData", "image data", flags=0x4000, children=[node("int", "size", 4), node("UInt8", "data", 1)])])
    def schema(n, counter=None):
        counter = [0] if counter is None else counter
        kind, name, size, flags, children = n
        index = counter[0]
        counter[0] += 1
        return (kind.encode()+b"\0"+name.encode()+b"\0"+struct.pack("<6i", size, index, 0, 1, flags, len(children))
                + b"".join(schema(c, counter) for c in children))
    def string(value):
        encoded = value.encode()
        return (struct.pack("<I", len(encoded))+encoded).ljust((4+len(encoded)+3)&~3, b"\0")
    # Color quadrants and transparent/soft-alpha blocks exercise orientation,
    # BC3 alpha endpoints and exact-zero transparency without game imagery.
    pixels = b"".join(bytes((40+(x//4)*8, 80+(y//4)*8, 120, (0, 64, 128, 255)[(x//4)%4]))
                      for y in range(height) for x in range(width))
    if texture_format == 12:
        pixels = bytes(width*height)
    data = string(name)+struct.pack("<4i???x2i2if3i", width, height, len(pixels), texture_format,
        False, False, True, 1, 2, 0, 1, 0., 0, 0, 1)+struct.pack("<i", len(pixels))+pixels
    data += bytes(-len(data)%4)
    metadata = b"3.5.6f4\0"+struct.pack("<ii", 7, 1)+struct.pack("<i", 28)+schema(tree)
    metadata += struct.pack("<ii", 0, 1)+struct.pack("<iIIiHH", 2, 0, len(data), 28, 28, 0)
    metadata += struct.pack("<i", 0)+b"\0"
    offset = (20+len(metadata)+15)&~15
    raw = (struct.pack(">4I", len(metadata), offset+len(data), 9, offset)+bytes(4)+metadata).ljust(offset, b"\0")+data
    header = b"UnityWeb\0"+struct.pack(">I", 3)+b"3.x.x\0"+b"3.5.6f4\0"+bytes(33)
    return pack(header, "CAB-synthetic-texture", raw, "lzma")


def index_schema() -> list:
    from UnityPy.helpers.TypeTreeHelper import TypeTreeNode

    def n(kind, name, size=-1, flags=0, children=()):
        return kind, name, size, flags, children

    def string(name):
        return n("string", name, flags=0x8000, children=[n("Array", "Array", children=[n("int", "size", 4), n("char", "data", 1)])])

    def ptr(name):
        return n("PPtr<Object>", name, children=[n("int", "m_FileID", 4), n("int", "m_PathID", 4)])

    def info(name):
        return n("AssetInfo", name, children=[n("int", "preloadIndex", 4), n("int", "preloadSize", 4), ptr("asset")])

    def vector(name, item):
        return n("vector", name, children=[n("Array", "Array", children=[n("int", "size", 4), item])])

    tree = n("AssetBundle", "Base", children=[string("m_Name"), vector("m_PreloadTable", ptr("data")),
        n("map", "m_Container", children=[n("Array", "Array", children=[n("int", "size", 4),
            n("pair", "data", children=[string("first"), info("second")])])]),
        info("m_MainAsset"), string("m_CustomSentinel")])
    result = []

    def flatten(node, level=0):
        kind, name, size, flags, children = node
        result.append(TypeTreeNode(m_Level=level, m_Type=kind, m_Name=name, m_ByteSize=size,
                                  m_Index=len(result), m_TypeFlags=0, m_Version=1, m_MetaFlag=flags))
        for child in children:
            flatten(child, level+1)
    flatten(tree)
    return result


def synthetic_card(logical="chara1_00474_01", pair=False, wrong_names=False) -> bytes:
    import UnityPy
    template = texture_bundle(16, 16, "synthetic")
    tex, = UnityPy.load(template).objects
    nodes = tex.get_typetree_nodes()
    base = tex.read_typetree()
    index = dict(m_Name="synthetic", m_PreloadTable=[], m_Container=[],
                 m_MainAsset=dict(preloadIndex=0, preloadSize=0, asset=dict(m_FileID=0, m_PathID=0)),
                 m_CustomSentinel="preserve native metadata and unrelated objects")
    objects = []
    suffixes = ["_3_01", "_1_01", *( ["_1_02", "_1_03"] if pair else [])]
    for pid, suffix in enumerate(suffixes, 2):
        name = logical+suffix
        image = Image.new("RGBA", SIZES[suffix], (80, 100, 130, 255))
        tree = rgba_tree(base, image, name.replace(logical, "chara1_00866_01") if wrong_names else name)
        objects.append((pid, 28, 28, nodes, encode(tree, nodes)))
        ptr = dict(m_FileID=0, m_PathID=pid)
        index["m_Container"].append((name, dict(preloadIndex=len(index["m_PreloadTable"]), preloadSize=1, asset=ptr)))
        index["m_PreloadTable"].append(ptr)
    schema = index_schema()
    objects.append((1, 142, 142, schema, encode(index, schema)))
    header, archive, _ = unpack(template)
    return pack(header, archive, serialize(objects, []), "lzma")


def clone(value):
    if isinstance(value, memoryview):
        return value.tobytes()
    if isinstance(value, dict):
        return {k: clone(v) for k, v in value.items()}
    if isinstance(value, (tuple, list)):
        return type(value)(clone(v) for v in value)
    return copy.deepcopy(value)


def schema_signature(obj) -> list:
    fields = ("m_ByteSize", "m_Index", "m_Level", "m_MetaFlag", "m_Name", "m_Type",
              "m_TypeFlags", "m_VariableCount", "m_Version", "m_RefTypeHash")
    return [tuple(getattr(node, field, None) for field in fields) for node in obj.get_typetree_nodes()]


def tree_equal(a, b) -> bool:
    if isinstance(a, (bytes, memoryview)) or isinstance(b, (bytes, memoryview)):
        return bytes(a) == bytes(b)
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(tree_equal(a[k], b[k]) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(tree_equal(x, y) for x, y in zip(a, b))
    return a == b


def texture_profile(tree: dict) -> dict:
    return {key: clone(tree[key]) for key in NATIVE_PROFILE}


def replace_cards(blob: bytes, logical: str, images: dict[str, Image.Image]) -> tuple[bytes, dict]:
    if not images or not set(images) <= {"_1_02", "_1_03"}:
        raise ValueError("only card textures may be changed")
    header, archive, raw, sf, objects, index_obj = read_bundle(blob)
    original_objects = dict(objects)
    baseline = {pid: (o.get_raw_data(), schema_signature(o), o.type.name) for pid, o in objects.items()}
    index = clone(index_obj.read_typetree())
    original_index = clone(index)
    mapped = exports(objects, index)
    donor = next(o for o in objects.values() if o.type.name == "Texture2D")
    modified, added = {}, []
    for suffix, image in images.items():
        name = logical+suffix
        if image.size != SIZES[suffix]:
            raise ValueError("wrong card canvas dimensions")
        obj = mapped.get(name)
        if obj is None:
            pid = max(objects)+1
            # ObjectReader.__getattr__ delegates to its reader; copy.copy's
            # __setstate__ probe recurses before that attribute is initialized.
            obj = object.__new__(type(donor))
            obj.__dict__.update(donor.__dict__)
            obj.path_id = pid
            obj.assets_file = sf
            objects[pid] = sf.objects[pid] = obj
            added.append(pid)
            ptr = dict(m_FileID=0, m_PathID=pid)
            index["m_Container"].append((name, dict(preloadIndex=len(index["m_PreloadTable"]), preloadSize=1, asset=ptr)))
            index["m_PreloadTable"].append(ptr)
        tree = rgba_tree(obj.read_typetree(), image, name)
        modified[obj.path_id] = obj.save_typetree(tree)
    if not tree_equal(index, original_index):
        index["m_Container"].sort(key=lambda pair: pair[0])
        modified[index_obj.path_id] = index_obj.save_typetree(index)
    node = (rebuild_v9_objects(raw, sf, original_objects, modified,
                               additions={pid: donor.path_id for pid in added}) if added
            else repack_serialized(raw, sf, modified))
    candidate = pack(header, archive, node, "lzma")
    _, actual_archive, _, checked_sf, checked, checked_index = read_bundle(candidate)
    if archive != actual_archive or set(checked) != set(objects):
        raise ValueError("archive or object table changed unexpectedly")
    untouched = []
    for pid, (data, schema, kind) in baseline.items():
        if checked[pid].type.name != kind or schema_signature(checked[pid]) != schema:
            raise ValueError("existing class/type tree changed")
        if pid not in modified:
            if checked[pid].get_raw_data() != data:
                raise ValueError("untouched object bytes changed")
            untouched.append(pid)
    actual = exports(checked, checked_index.read_typetree())
    for suffix, expected in images.items():
        obj = actual[logical+suffix]
        if obj.read_typetree()["m_Name"] != logical+suffix or texture_image(obj).tobytes() != expected.tobytes():
            raise ValueError("card name/orientation/RGBA pixels differ on readback")
        if texture_profile(obj.read_typetree()) != NATIVE_PROFILE | {"m_TextureFormat": 4}:
            raise ValueError("native sampling settings changed")
    for key in ("signature", "format", "player_version", "engine_version"):
        if header_info(blob)[key] != header_info(candidate)[key]:
            raise ValueError("legacy container version changed")
    if checked_sf.header.version != sf.header.version:
        raise ValueError("serialized version changed")
    return candidate, dict(added_path_ids=added, modified_path_ids=sorted(modified),
                           untouched_byte_identical_path_ids=untouched, archive=archive)
