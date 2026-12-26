# Factory MAC extraction for the verified QY layout; never writes factory data.
rax_qy_mac() {
	local base compact mac first nic
	base=$(mtd_get_mac_text tzparam 0x5d3830 17 | tr 'A-F' 'a-f')
	compact=$(mtd_get_mac_text tzparam 0x4a2576 12 | tr 'A-F' 'a-f')
	if ! echo "$base" | grep -Eq '^([0-9a-f]{2}:){5}[0-9a-f]{2}$' ||
	   [ "$base" != "$compact" ]; then
		logger -t rax-qy 'Factory MAC records invalid or inconsistent; calibration MAC unchanged'
		return 1
	fi
	first=${base%%:*}
	if [ "$base" = '00:00:00:00:00:00' ] || [ "$((0x$first & 1))" -ne 0 ]; then
		logger -t rax-qy 'Invalid factory unicast MAC; calibration MAC unchanged'
		return 1
	fi
	# macaddr_add increments 24 NIC bits, while native NVMEM increments 48.
	# Reject a carry boundary so both paths retain the exact same mapping.
	nic=${base#*:*:*:}
	nic=$(echo "$nic" | tr -d ':')
	if [ "$((0x$nic + 3))" -gt 16777215 ]; then
		logger -t rax-qy 'Factory MAC indices overflow NIC range; calibration MAC unchanged'
		return 1
	fi
	mac=$(macaddr_add "$base" "$1")
	printf '%s\n' "$mac"
}
