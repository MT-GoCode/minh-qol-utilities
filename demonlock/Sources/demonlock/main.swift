import ContentGuardEngine
import DemonlockCore

let arguments = CommandLine.arguments.dropFirst()
if arguments.first == "contentguard" { runContentGuardEngine(Array(arguments.dropFirst())) }
demonlockMain()
