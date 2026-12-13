import SwiftUI

@main
struct NVRProApp: App {
    @StateObject private var api = NVRClient()

    var body: some Scene {
        WindowGroup {
            if api.isLoggedIn {
                MainTabView()
                    .environmentObject(api)
                    .preferredColorScheme(.dark)
            } else {
                LoginView()
                    .environmentObject(api)
                    .preferredColorScheme(.dark)
            }
        }
    }
}

