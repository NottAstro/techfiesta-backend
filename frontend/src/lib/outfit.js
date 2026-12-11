// The Adventurer head is centred at x=380, with its chin around y=610.
const details = {
  Tee: '<path d="M304 637Q370 712 443 638" fill="none"/>',
  Hoodie: '<path d="M271 652Q241 573 332 576L378 631L425 574Q509 578 484 652L383 686Z" fill="#262334"/><path d="M355 676l-6 53m59-53 8 53" stroke="#fff3dc"/>',
  Varsity: '<path d="M292 637L351 621L380 668L414 620L458 638L422 685H338Z" fill="#fff0d3"/><path d="M383 674v94M172 714l65 29m-74-14 65 29m360-41-57 23m66-10-57 23" fill="none" stroke="#fff0d3"/><circle cx="399" cy="701" r="5" fill="#fff0d3"/>',
  Kurta: '<path d="M315 633l11-26 49 20 48-21 15 26-56 27Z" fill="#f0ce8a"/><path d="M377 654v76h14v-79" fill="none"/><circle cx="384" cy="674" r="3"/><circle cx="384" cy="697" r="3"/>',
  Overalls: '<path d="M266 642l31-8 14 61h135l16-61 32 10-16 123H285Z" fill="#355375"/><path d="M343 710h72v22q-34 29-72 0Z" fill="none" stroke="#e8c991"/><circle cx="299" cy="685" r="6" fill="#ffd168"/><circle cx="456" cy="685" r="6" fill="#ffd168"/>'
};
export function dressedPortrait(head, avatar) {
  const garment = '<path d="M130 785Q139 692 213 667L306 632Q377 666 447 632L536 665Q612 684 633 785Z" fill="#' + avatar.outfitColor + '"/>';
  return '<svg xmlns="http://www.w3.org/2000/svg" width="512" height="512" viewBox="0 0 762 762"><rect width="762" height="762" fill="#' + avatar.backgroundColor + '"/><g stroke="#201a25" stroke-width="7" stroke-linejoin="round" stroke-linecap="round"><path d="M326 559v85q48 57 105 1l-8-91Z" fill="#' + avatar.skinColor + '"/>' + garment + details[avatar.outfit] + '</g>' + head + '</svg>';
}
