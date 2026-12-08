"""초대 단어 코드용 영어 단어 목록. 쉬운 소문자 단어만 쓴다. 6개를 고르면 약 60비트다(단어마다 약 10비트)."""
_RAW = """
able acid acorn actor adapt admit adult agent agree ahead alarm album alert alive allow alone along alpha amber
ample angel angle ankle apple april apron arbor arena argue armor arrow aside atlas attic audio aunt avoid awake
award aware bacon badge bagel baker balsa bamboo banjo barn basil basin batch beach beacon beard beast bench berry
bike bird birth black blade blank blast blaze blend bless blink bloom blue blush board boat bonus book boost boot
border bottle bounce brain brake brave bread brick bride brief bright bring broad brook broom brown brush bubble
bucket budget buffalo build bunny burn bush butter button cabin cable cactus cake calm camel camp canal candle candy
canoe canvas canyon cape captain carbon card cargo carpet carrot carry cart case castle cat catch cattle cave cedar
cello cement chain chair chalk champ change chart chase cheek cheer chef cherry chess chest chick chief child chill
chime chip choice chord chorus cider cigar circle city civic claim clap class clay clean clear clerk click cliff
climb clock cloud clover clown club coach coast cobra cocoa coconut coffee coin color comet comic coral cork corn
cotton couch cousin cover crab craft crane crash crate crawl cream creek crest crew crisp crop cross crowd crown
crumb crush crust cube cup curb curry curve cushion cycle daily daisy dance dandy dark dash date dawn deal debate
decay deck deer delta denim depth desert desk dial diary diner dingo dinner disco dish ditch diver dock doctor
dog doll dome donut door dove dozen draft dragon drain drama dream dress drift drill drink drive drum duck dune
dusk dust eager eagle early earth easel east easy echo edge eight elbow elder elf elite elk elm ember emerald
empty enjoy enter entry equal error essay event every exact exit extra fable face fact fair fairy faith falcon
fall false fame fancy farm fast fate fawn feast fence ferry fever fiber field fifth fig film final finch find
finger fire firm first fish five flag flame flash flat fleet flint float flock flood floor flour flower flute
fly foam focus fog foil folk food forest forge fork form fort forum fossil fox frame fresh friend frog front
frost fruit fudge fuel fun funny fur gadget gallop game garden garlic gate gear gem ghost giant gift ginger
giraffe glad glass glide globe glove glow glue goat gold golf good goose grace grade grain grand grape grass
gravy great green grid grin grip grove guard guest guide guitar gulf gull habit hail hair half hall hammer
hand happy harbor hard harp harvest hat hawk hazel head heart heat hedge hello helmet help hen herb hero hill
hint hippo hobby hockey holly home honey hood hook hope horn horse hotel hound house hover human humor hurry
hut ice icon idea igloo image inch index ink inner iris iron island ivory ivy jacket jade jam jar jazz jelly
jewel jigsaw join joke jolly journey joy judge juice jump jungle junior kayak keen kettle key kick kind king
kite kitten kiwi knee knife knit knob knot koala label lace ladder lake lamb lamp land lane lark laser latch
laugh lava lawn layer leaf learn lemon lens level lever light lilac lily limb lime line linen lion list lizard
llama loaf lobby local lodge loft logic long loop lotus loud lucky lunch lyric magic magnet maize major mango
maple marble march mark market mask match maze meadow medal melon memo mend menu mercy merry metal meter mild
mile milk mill mind mine mint mirror mist mitten mix model moist moon moose moss moth motor mound mouse mouth
movie mud mug mule music myth nacho nail name navy neat nectar nest net never new nickel night noble nod noise
noodle north nose note novel nudge nurse nut oak oasis oat ocean offer often oil olive onion opal open opera
orange orbit orchid order organ otter ounce outer oval oven owl owner oxen oyster pace paddle page paint pair
palm panda panel paper parade park parrot party pasta patch path pause peace peach peak pearl pecan pedal pen
penny pepper perch pet piano pickle picnic piece pigeon pilot pine pink pipe pixel pizza plain plan plane plank
plant plaza plot plum plush poem poet point polar pond pony pool poppy porch port pose post pot pouch pound
power prawn press price pride prince print prize proof proud pulse pump punch pupil puppy pure purple purse
puzzle quail quake queen quest quick quiet quilt quiz rabbit race radar radio raft rail rain raisin ranch range
rapid raven razor reach ready realm reed relax relay reply rhino rhyme ribbon rice rich ride ridge right ring
river road roast robin robot rock rocket roll roof room root rope rose round route royal ruby rug rule rumor
rush rust sack saddle safe sage sail salad salmon salt sand sauce saw scale scarf scene scoop scout screw sea
seal seat seed seven shade shake shape share shark sharp shed sheep sheet shelf shell shine ship shirt shoe
shop shore short shout show shrimp side sight silk silly silver simple sing sink siren six size skate sketch
ski skill skin skirt sky slate sleep slice slide slim slope slow small smart smile smoke snack snail snake
snap snow soap sock sofa soft solar solid song sonic sort soul sound soup south space spade spark speak speed
spell spice spider spike spin spoon sport spot spray spring spruce square squid stable staff stage stair stamp
stand star start state steam steel stem step stick still stone stool storm story stove straw stream street
strip study stump style sugar suit summer sun super surf swamp swan sweet swift swim swing sword table tackle
tail talk tall tango tape target task taste teach team tent term test thick thorn three thumb tide tiger tile
time tiny tip toast today token tomato tone tool tooth top torch tower town toy trace track trade trail train
tray tree trend trial tribe trick trip troop truck trunk trust tube tulip tuna tunnel turn turtle twig twin
umbra uncle union unit upper urban usual vague valley value van vase vault velvet verse vest video view villa
vine violet viola visit vivid voice volume vote wagon waist walk wall walnut waltz warm wash watch water wave
wax way wealth weave web wedge week west whale wheat wheel whip white wide wild willow wind window wine wing
winter wire wise wish wolf wood wool word work world worm wrap wren yard yarn year yellow yoga young youth
zebra zero zest zinc zone zoom
"""
WORDS = tuple(dict.fromkeys(_RAW.split()))  # 중복은 하나만 남긴다
assert len(WORDS) >= 1024, f"단어 목록이 모자란다: {len(WORDS)}"
assert all(w.isascii() and w.isalpha() and w.islower() and 3 <= len(w) <= 8 for w in WORDS), "목록 형식 오류"
