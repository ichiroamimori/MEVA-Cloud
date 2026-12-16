window.MevaRobotCatalog = {
  async load() {
    const response = await fetch('/api/retarget/robots', {cache: 'no-store'});
    const data = await response.json();
    if (!response.ok) {
      throw new Error(typeof data.detail === 'string' ? data.detail : JSON.stringify(data.detail));
    }
    return data;
  },

  render(select, data, fixedVariant) {
    select.replaceChildren();
    for (const robot of (data.robots || []).filter(item => item.enabled !== false)) {
      const group = document.createElement('optgroup');
      group.label = robot.manufacturer_name || robot.manufacturer_id;
      for (const variant of (robot.variants || []).filter(item => item.enabled !== false)) {
        if (fixedVariant && variant.id !== fixedVariant) continue;
        const option = document.createElement('option');
        const shortName = variant.short_name || variant.name || variant.id;
        option.value = [robot.manufacturer_id, robot.robot_id, variant.id].join('|');
        option.textContent = `${robot.robot_name} / ${shortName}`;
        Object.assign(option.dataset, {
          manufacturerId: robot.manufacturer_id,
          manufacturerName: group.label,
          robotId: robot.robot_id,
          robotName: robot.robot_name || robot.robot_id,
          variantId: variant.id,
          variantName: variant.name || variant.id,
          variantShortName: shortName,
        });
        group.append(option);
      }
      if (group.children.length) select.append(group);
    }
    const available = select.options.length > 0;
    if (!available) select.add(new Option('No enabled Robot Variant', ''));
    select.disabled = !available || Boolean(fixedVariant);
    return available;
  },
};
