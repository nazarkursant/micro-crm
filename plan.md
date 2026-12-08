0) read this doc - before execute anything on app - sort by type, make execution plan in correct order for time and token optimization, ask me questions if something not clear, if i miss something - point me, create separate md and log so i can just say (work on issue N)
1) ADD EXPANCES/PROFIT TAB/page
    GRAB xlsx from grive   
    can add expenses
        chose category 
            3dprinter
            glass
            concrete
            mold
            tools
            misculenois
        chose price
        tracking number (not nessesary)
        notes (tracking number (not nessesary))
    all add up in table
    can add sales
        on expenses page button "add sale"
            searh by name or sku item or "custom sale"
            amount
            sourse of sale
                etsy
                fb
                hand
                ig
                tiktok
                else
            price
                suggest from sku
                can be rewriten
            commision yes/no
                esty rate
                fb 10%
                custom
        add "sale button" to every item with prefilled sku
            inside gift option  
                count as expense but for cost not price 
    spent/make/profit on top of page
        if spent<make profit=green
        else profit=red
    find out about etsy api connection
2) add "Supply" as another collection but different
        for track
            bamboo stalks
             fillament
             glass tubes
                4"
                6"
                8"
             sand
             concrete
             etc
        links for supply
        price per unit
        add suply button
            chose type
                create or chose existing
                units
                    piesces
                    lb
                    oz
                    etc
                anount
                price
                calculate price per unit
3) rename items - edit allow
4) make custom sku for collection - that will not change if collection name change
5) agents info
    create md what info should designers live in json
    designer agent
        instuction for folder /stl for etsy
        instuction for folder /forma
    grab json when upload stl folder and fill info
        grab what they both give, give me list, ask what to add
    so every file is described
6) idea is we collect all info here, all images, sizes, price 
    agent who will make etsy listing not made up anything just read crm and execute exept some description
7) analytics tab - simple, on bottom of expenses page 
    mothly revenue
    mountly sales
    your suggestion for last 12 mount so i can see progres/regress
8) when i press create web page buttton it leave log  
    created prompt will say read log - add all those pages and delete lines from log if you finished
9) add standart for preview 
    propagation 1 is not good bc not fully visible
        thats for agenst in stl for etsy and forma
10) add doc collection (like supply but for docs)
         can add docs
            etsy listing rules
            glass info
            printer info
            etc
        agent can read them if i need something
        collect them from /stl for etsy and / forma and add by yourself
        brend identity from me- repo
        photo gideline
        anything usefull for this project
    all them in /local/doc bc thats not app docs but user
11) images copy into folder when i upload them
    folder structure nice and clean
        -collection
            -sub-collection
                -sku
                    stl
                        -stl folder if its multiple stl item
                    json
                    -photo
                        -raw
                        -clean
                    txt 
                    zip if any (/stl for etsy use them for upload)
            -sub-collection
    did i miss something
12) chose extra for item  -  idk how to do it correctly 
    we chose for item extra stuff inside item or colletion
        example "Concrete Propagation Station with Glass"  physical object selling with 1 glass tube and 1 bamboo stalk 
        we shuold track wich glass (4" 6" 8") And what bamboo (6" 8" 8" curly )  we make sale so its remove from supply correct item          
13) make more visible diifernce betwenn "phusical object" and "digital downloads"
    also supplu tab
    ask for what i think bed design ill show you screen shots you will fix ,add into existing desing file changes for future execution
        should we start from that?
14) if i upload stl - it will check folder for files (png jpg md txt json zip) with names or other paramets and suggest to add it to item (obvios one) - find out
15) fix website images galery and some other issues
16) every digital should have one irl image in library - to do 
17) review finish unify output for /forma and /stl for esty - they do job differently find out how they have different but we can use it same way 
    prompt for them ill send once so they change skill and will send me output alsway in review folder
18) internal to do list
    collect task from all uploaded files and i can read and execute
        first go older task
            if i have everything for listing but dont have only web page or only etsy listing - this task go top
            agents need to close task by themself
                agent who upload draft for etsy close etsy draft ticket
                    add esty draft to do for item
                made images for preview in digital item - close ticket
    that what i ment - it should be easy to acces and navigate for agents - protocol
19) what usualy crm system like that have - never used before
20) bundle for digital product
    add bundle creation page
        im chosing didgital items
            script make license
            zip with items
        make promt with what items i grab
            one for making preview images agent
            one for etsy listing maker
        bundles live separatly from collections 
            shiould also have
                link
                price
                images
                etc
21) LINK AS NEW ATRIBUTE to collection
22) read google doc api for site visits analytic once a day
23) WEB site. optimization
    - google console bla bla
        what people looking
            give them solution so we more in searh
            idea for calculator of how many stems in what size of vase
                how long should be stem for height of vase - make it interactive
24) we can rent vases for events - kirkland, east side - everything neabyr Seattle
25) courages/ buteneires - just add and will see how many reques - kirkland 
26) add  molds images
27) unify image proportion fro website 
28) im i cooked?
29) website make visual diff for digital and physaical items   
        read and make changes in site design file
30) for digital downloads add more pictures
    aslo change image generator for this 
    physiac object too
31) add google analytics tag?
32) add some kind of preview to review tab -   
    find out how beter do when /forma fo exaple send me 10 design images first and i need to evalute them - chose some
        later she will submit new submision for stl or another batch, clean from first submision those that was moved to next stage 
            i can delete sumbison 
                trash bucket
            if i dont liike them
        image reff if exsist should be side by side with submision item so i can easy compare 
33) add idea board under desing review 
     i can drop images
     select and premade 2 promot - not just copy button
    field where prompt prewritten and i can rewrirte and save  
        when i press copy it will grab path instead of [image]
        
34) cmnd z 
35) simplify log history 
    no need to collect that much info 
        item added
        etsy link live
        web page created
        web page added
    thats it 
    maybe suggest
36) create pages fro whoole sub -collection scriptt
