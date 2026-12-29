fn main() {
    println!("cargo:rerun-if-env-changed=DAXI_BUNDLED_SERVER_URL");
}
