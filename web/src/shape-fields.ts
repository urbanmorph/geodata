/** What a drawing program wrote about the shape, not about the place: the Filter panel and a place's card leave
 *  these columns out. */
export const SHAPE_STAT_RX = /^(shape_?_?(leng?|length|area)(_?\d+)?|st_(area|length|perimeter)\b.*|cent_[xy]|objectid_?\d+|fid_\d+|gid_\d+|tessellate|extrude|visibility|draworder|altitudemode|new_geom_i|gmrotation|globalid|gisglobalid)$|^st_(area|length)_|st(area|length)\(\)$|\.(area|len)$|^shape_?le(n|_)/i;
