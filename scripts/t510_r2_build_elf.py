import os, sys, shutil, vitis

xsa_path   = os.path.abspath(sys.argv[1])
sw_src_dir = os.path.abspath(sys.argv[2])
ws_dir     = os.path.abspath(sys.argv[3])

if os.path.exists(ws_dir):
    shutil.rmtree(ws_dir)
os.makedirs(ws_dir, exist_ok=True)

client = vitis.create_client()
client.set_workspace(path=ws_dir)

platform = client.create_platform_component(
    name="t510_r2_plat",
    hw_design=xsa_path,
    os="standalone",
    cpu="psu_cortexa53_0",
    no_boot_bsp=True,
)
domain = platform.get_domain(name="standalone_psu_cortexa53_0")
domain.set_lib(lib_name="libmetal")
platform.build()

xpfm = os.path.join(ws_dir, "t510_r2_plat", "export", "t510_r2_plat", "t510_r2_plat.xpfm")
app = client.create_app_component(
    name="t510_r2_app",
    platform=xpfm,
    domain="standalone_psu_cortexa53_0",
    template="empty_application",
)
app.import_files(from_loc=sw_src_dir, dest_dir_in_cmp="src")
app.build()

vitis.dispose()
print("VITIS_ELF_BUILD_DONE")
