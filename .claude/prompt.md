
i need to build an mcp host using nothing but fastmcp and prefab components. the idea is to build a watchlist tracker that tracks the shows i wanna watch and brings in information for them

it needs to have a static conversation history bar on the left side 20% of the screen, resizable, the rest of the screen is a dynamic window which renders "widgets" or pre defined prefab components based on the user's prompt, it generates a ui using those widgets in a structured call

the conversation history pane needs to have an agentic state and memory in session, but can be cleared with a clear all button which also de-renders the dynamic side. 

the agent loop needs some tools over and above the widgets you create - 1 tool to pull data from some source of tv shows database(figure it out), 1 tool for crud operations on a local watchlist.json

for example - user types : fetch some drama shows for me, add them to my watchlist and then create a bart chart of their ratings
first this triggers the tool for show fetching, then triggers tool for crud operation on watchlist.json, then chooses approproate widgets using structured calling to render a ui completely in prefab componenets
then if the followup question is "ok now make a small quiz on this show", then it re makes the dynamic side of the page using structured calling of the prefab widgets approoately

ctreate as many widgets as you want, static, buttons, charts, everything you can think of to make it interateing

use this link to understand fast mcp and prefab - https://gofastmcp.com/getting-started/welcomez
also always work in a conda env